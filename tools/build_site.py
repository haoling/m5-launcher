#!/usr/bin/env python3
"""GitHub Pages に載せるサイトを組み立てる。

出力（--out、既定は _site/）:
  index.html など           web/ の中身（Webフラッシャーとアプリ一覧）
  apps/index.json           配信するアプリの一覧（同期アプリが読む）
  apps/<id>/...             アプリのファイル
  firmware/<device>/        ファームと ESP Web Tools 用の manifest.json
  firmware/info.json        ファームの有無と版（ページ表示用）
  device/files.json         ランチャー（/flash に入るファイル）の一覧（ページの「ランチャーだけ更新」用）
  device/...                ランチャーと内蔵アプリのファイル（/flash からの相対パス）

使い方:
  python3 tools/build_site.py --firmware-dir build/firmware --out _site
"""

import argparse
import datetime
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVICES = {
    "core2": {"label": "M5Core2", "chip": "ESP32"},
    "paper": {"label": "M5Paper", "chip": "ESP32"},
}
# 端末側でそのまま URL やパスに使うので、ファイル名は ASCII に限る
SAFE_PATH = re.compile(r"^[A-Za-z0-9._\-/]+$")
SKIP = {"__pycache__", ".DS_Store"}


def fail(msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_app(app_dir):
    app_id = app_dir.name
    if not SAFE_PATH.match(app_id) or "/" in app_id:
        fail(f"アプリ id に使えない文字があります: {app_id}")
    meta = json.loads((app_dir / "app.json").read_text(encoding="utf-8"))
    if "name" not in meta:
        fail(f"{app_id}/app.json に name がありません")
    entry = meta.get("entry", "main.py")
    if not (app_dir / entry).exists():
        fail(f"{app_id}: 起動ファイル {entry} がありません")
    for dev in meta.get("devices", []):
        if dev not in DEVICES:
            fail(f"{app_id}: 知らない端末 {dev}（{', '.join(DEVICES)} のどれか）")
    if not (app_dir / meta.get("icon", "icon.png")).exists():
        print(f"warning: {app_id}: アイコンがありません（頭文字で代用されます）")

    files = []
    for p in sorted(app_dir.rglob("*")):
        if p.is_dir() or any(part in SKIP or part.startswith(".") for part in p.parts):
            continue
        rel = p.relative_to(app_dir).as_posix()
        if not SAFE_PATH.match(rel):
            fail(f"{app_id}: ファイル名は ASCII にしてください: {rel}")
        files.append({"path": rel, "sha256": sha256(p), "size": p.stat().st_size})
    return app_id, meta, files


def build_apps(out):
    apps = []
    for app_dir in sorted((ROOT / "apps").iterdir()):
        if not (app_dir / "app.json").exists():
            continue
        app_id, meta, files = load_app(app_dir)
        if meta.get("builtin"):
            continue  # ファームに同梱するアプリは配信しない
        dest = out / "apps" / app_id
        for f in files:
            (dest / f["path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(app_dir / f["path"], dest / f["path"])
        entry = {"id": app_id}
        for key in ("name", "description", "version", "devices", "order", "icon"):
            if key in meta:
                entry[key] = meta[key]
        entry["files"] = files
        apps.append(entry)
        print(f"app: {app_id} ({len(files)} files)")
    index = {
        "format": 1,
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "apps": apps,
    }
    (out / "apps").mkdir(parents=True, exist_ok=True)
    (out / "apps" / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def build_device(out, version):
    """ファームの /flash に入るファイル（firmware/overlay.sh と同じもの）を並べる。"""
    files = []  # (/flash からの相対パス, 元ファイル)
    for name in ("boot.py", "main.py"):
        files.append((name, ROOT / "device" / name))
    clean = ["launcher"]
    for p in sorted((ROOT / "device" / "launcher").rglob("*")):
        if p.is_file() and not any(part in SKIP for part in p.parts):
            files.append(("launcher/" + p.relative_to(ROOT / "device" / "launcher").as_posix(), p))
    for app_dir in sorted((ROOT / "apps").iterdir()):
        if not (app_dir / "app.json").exists():
            continue
        app_id, meta, app_files = load_app(app_dir)
        if not meta.get("builtin"):
            continue
        clean.append("apps/" + app_id)
        for f in app_files:
            files.append((f"apps/{app_id}/{f['path']}", app_dir / f["path"]))

    listing = []
    for rel, src in files:
        if not SAFE_PATH.match(rel):
            fail(f"ファイル名は ASCII にしてください: {rel}")
        dest = out / "device" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        listing.append({"path": rel, "sha256": sha256(src), "size": src.stat().st_size})
    data = {"format": 1, "version": version, "files": listing, "clean": clean}
    (out / "device" / "files.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"device: {len(listing)} files")


def build_firmware(out, fw_dir, version):
    info = {"version": version, "devices": {}}
    for dev, d in DEVICES.items():
        src = fw_dir / f"{dev}.bin" if fw_dir else None
        if not src or not src.exists():
            print(f"firmware: {dev} なし")
            info["devices"][dev] = None
            continue
        dest = out / "firmware" / dev
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / "firmware.bin")
        manifest = {
            "name": f"m5-launcher for {d['label']}",
            "version": version,
            # 書き込み時に「全消去するか」を聞く（初回は消去がおすすめ）
            "new_install_prompt_erase": True,
            "builds": [{"chipFamily": d["chip"], "parts": [{"path": "firmware.bin", "offset": 0}]}],
        }
        (dest / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        info["devices"][dev] = {"label": d["label"], "size": src.stat().st_size}
        print(f"firmware: {dev} {src.stat().st_size} bytes")
    (out / "firmware").mkdir(parents=True, exist_ok=True)
    (out / "firmware" / "info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site")
    ap.add_argument("--firmware-dir", help="core2.bin / paper.bin を置いたディレクトリ")
    ap.add_argument("--version", default="dev")
    args = ap.parse_args()

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)
    (out / ".nojekyll").write_text("")
    build_apps(out)
    build_device(out, args.version)
    build_firmware(out, Path(args.firmware_dir) if args.firmware_dir else None, args.version)


if __name__ == "__main__":
    main()
