#!/usr/bin/env python3
"""GitHub Pages に載せるサイトを組み立てる。

出力（--out、既定は _site/）:
  index.html など           web/ の中身（トップ・書き込み・変換・送信の各ページ）
  m5-inbox-send.py          受け取り箱へ送るコマンド（tools/ から。送信ページからダウンロードする）
  m5book-convert.py         本を .m5b に変換するコマンド（tools/ から。変換ページからダウンロードする）
  apps/index.json           配信するアプリの一覧（同期アプリが読む）
  apps/<id>/...             アプリのファイル（大きいモジュールは .mpy にコンパイルしたもの。下を参照）
  firmware/<device>/        ファーム（firmware.bin、0x0 から書く）
  firmware/info.json        ファームの有無と版（ページ表示用）
  device/files.json         ランチャー（/flash に入るファイル）の一覧（端末の初回起動・アプリ同期・
                            書き込みページの「ランチャーを更新」が使う）
  device/...                ランチャーと内蔵アプリのファイル（/flash からの相対パス）

使い方:
  python3 tools/build_site.py --firmware-dir build/firmware --out _site

配信するアプリ（builtin でないもの）の .py のうち、MPY_MIN_SIZE 以上で起動ファイルでないものは、
mpy-cross で .mpy にコンパイルして配る（端末で import するときのコンパイルの時間とメモリを省く）。
mpy-cross はファームの MicroPython と同じ版が要る（tools/mpy-cross-version.txt。pip の mpy-cross。
firmware/uiflow-version.txt を上げたら、UIFlow2 の micropython サブモジュールの版に合わせて上げる）。
--no-mpy なら .py のまま配る。
"""

import argparse
import datetime
import hashlib
import json
import re
import shutil
import subprocess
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
# これ以上の大きさの .py を .mpy にする（バイト）
MPY_MIN_SIZE = 12 * 1024
# ネイティブコード（@micropython.native など）は -march が要り、端末の CPU に縛られるので .py のまま
NATIVE = re.compile(r"micropython\.(native|viper|asm_)|@native\b|@viper\b")
MPY_CROSS_VERSION = (ROOT / "tools" / "mpy-cross-version.txt").read_text().strip()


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


def find_mpy_cross(cmd):
    """mpy-cross を探し、ファームの MicroPython と同じ版かを確かめる。"""
    exe = shutil.which(cmd)
    if not exe:
        fail(
            f"mpy-cross が見つかりません（pip install mpy-cross=={MPY_CROSS_VERSION}、"
            "または --no-mpy で .py のまま配る）"
        )
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, check=True).stdout
    want = "v" + MPY_CROSS_VERSION.split(".post")[0] + " "
    if want not in out:
        fail(f"mpy-cross の版がファームと違います（{MPY_CROSS_VERSION} が要る）: {out.strip()}")
    return exe


def should_compile(app_dir, meta, path):
    if not path.endswith(".py") or path == meta.get("entry", "main.py"):
        return False
    src = app_dir / path
    if src.stat().st_size < MPY_MIN_SIZE:
        return False
    return not NATIVE.search(src.read_text(encoding="utf-8"))


def compile_mpy(mpy_cross, src, rel, dest):
    # -s はトレースバックに出るファイル名（.py の名前のままにしておく）
    subprocess.run([mpy_cross, "-s", rel, "-o", str(dest), str(src)], check=True)


def build_apps(out, mpy_cross):
    apps = []
    for app_dir in sorted((ROOT / "apps").iterdir()):
        if not (app_dir / "app.json").exists():
            continue
        app_id, meta, files = load_app(app_dir)
        if meta.get("builtin"):
            continue  # ファームに同梱するアプリは配信しない
        dest = out / "apps" / app_id
        for i, f in enumerate(files):
            (dest / f["path"]).parent.mkdir(parents=True, exist_ok=True)
            if mpy_cross and should_compile(app_dir, meta, f["path"]):
                rel = f["path"][:-3] + ".mpy"
                compile_mpy(mpy_cross, app_dir / f["path"], f["path"], dest / rel)
                files[i] = {"path": rel, "sha256": sha256(dest / rel), "size": (dest / rel).stat().st_size}
                print(f"  mpy: {app_id}/{f['path']} {f['size']} -> {files[i]['size']} bytes")
            else:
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
    """端末の /flash に入るファイル（ランチャー本体と内蔵アプリ）を並べる。

    ファームには boot.py・main.py・installer.py しか入っておらず（firmware/overlay.sh）、残りは
    端末が初回起動時とアプリ同期でここから取ってくる。
    """
    files = []  # (/flash からの相対パス, 元ファイル)
    for name in ("boot.py", "main.py", "installer.py"):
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
        info["devices"][dev] = {"label": d["label"], "chip": d["chip"], "size": src.stat().st_size}
        print(f"firmware: {dev} {src.stat().st_size} bytes")
    (out / "firmware").mkdir(parents=True, exist_ok=True)
    (out / "firmware" / "info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site")
    ap.add_argument("--firmware-dir", help="core2.bin / paper.bin を置いたディレクトリ")
    ap.add_argument("--version", default="dev")
    ap.add_argument("--mpy-cross", default="mpy-cross", help="mpy-cross のコマンド")
    ap.add_argument("--no-mpy", action="store_true", help=".mpy にコンパイルせず .py のまま配る")
    args = ap.parse_args()

    mpy_cross = None if args.no_mpy else find_mpy_cross(args.mpy_cross)
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)
    (out / ".nojekyll").write_text("")
    for name in ("m5-inbox-send.py", "m5book-convert.py"):
        shutil.copy2(ROOT / "tools" / name, out / name)
    build_apps(out, mpy_cross)
    build_device(out, args.version)
    build_firmware(out, Path(args.firmware_dir) if args.firmware_dir else None, args.version)


if __name__ == "__main__":
    main()
