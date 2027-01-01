#!/usr/bin/env python3
"""GitHub Pages に載せるサイトを組み立てる。

出力（--out、既定は _site/）:
  index.html など           web/ の中身（トップ・書き込み・変換・送信の各ページ）
  m5-inbox-send.py          受け取り箱へ送るコマンド（tools/ から。送信ページからダウンロードする）
  m5book-convert.py         本を .m5b に変換するコマンド（tools/ から。変換ページからダウンロードする）
  clock-layouts-builtin.json 時計の内蔵の配置（画面の大きさごと。時計の配置ページが「内蔵の配置から」で使う）
  apps/index.json           配信するアプリの一覧（同期アプリが読む）
  apps/<id>/...             アプリのファイル（.py と、それをコンパイルした .mpy の両方。下を参照）
  firmware/<device>/        ファーム（firmware.bin、0x0 から書く）
  firmware/info.json        ファームの有無と版（ページ表示用）
  fonts/                    リーダーの共通フォントと Noto（--fonts-dir の中身。tools/make_shared_fonts.py で作る。
                            端末はアプリ同期で共通フォントを取ってきて、変換ページとコマンド版は Noto を使う）
  device/files.json         ランチャー（/flash に入るファイル）の一覧（端末の初回起動・アプリ同期・
                            書き込みページの「ランチャーを更新」が使う）
  device/...                ランチャーと内蔵アプリのファイル（/flash からの相対パス。.py と .mpy の両方）
  kindle/files.txt          Kindle の実行環境（/mnt/us/m5kindle/）の一覧。1 行に「sha256 大きさ パス」
  kindle/...                その中身（--kindle-bin の micropython、run.sh、runtime/、--kindle-fonts の fonts/）と
                            install.sh（初回用）
  kpm/manifest.json         KPM（Kindle Package Manager）の配布元。manifest.v2.json も同じ中身（kindle/kpm/）
  kpm/packages/...          そのパッケージ（.kpkg）
  pcpen/M5PcPen.exe         M5PcPen（Kindle と PC）の Windows 側（--pcpen-exe があれば）
  pcpen/M5PcPen.swift       M5PcPen（Kindle と PC）の Mac 側（swift M5PcPen.swift で動かす）

使い方:
  python3 tools/build_site.py --firmware-dir build/firmware --fonts-dir build/shared-fonts --out _site

.py は mpy-cross で .mpy にコンパイルし、.py と .mpy の両方を置く（端末で import するときの
コンパイルの時間とメモリを省くため）。一覧（apps/index.json の各アプリと device/files.json）の
  files        .py の代わりに .mpy を入れる一覧（ふだん使う）
  debug_files  .py のまま入れる一覧（/sd/config/launcher.json の "debug": true のときに使う）
を載せる。起動に要る boot.py・main.py・installer.py（/flash 直下）だけは、どちらも .py のまま。
mpy-cross はファームの MicroPython と同じ版が要る（tools/mpy-cross-version.txt。pip の mpy-cross。
firmware/uiflow-version.txt を上げたら、UIFlow2 の micropython サブモジュールの版に合わせて上げる）。
--no-mpy なら .mpy を作らず、files も .py のままにする（debug_files は載せない）。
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
    # 脱獄した Kindle（kindle/）。ファームは無く、実行環境は kindle/ に置く（build_kindle）
    "kindle": {"label": "Kindle", "chip": None, "firmware": False},
}
# 端末側でそのまま URL やパスに使うので、ファイル名は ASCII に限る
SAFE_PATH = re.compile(r"^[A-Za-z0-9._\-/]+$")
SKIP = {"__pycache__", ".DS_Store"}
# /flash 直下の起動ファイル。MicroPython は boot.py・main.py を .py でしか読まず、installer.py は
# ファームにも入っているので、.mpy にはしない
DEVICE_BOOT = ("boot.py", "main.py", "installer.py")
# ネイティブコード（@micropython.native など）を含むものは、端末の CPU（ESP32 = xtensawin）向けに出す
NATIVE = re.compile(r"@micropython\.(native|viper|asm_xtensa)\b")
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


def compile_mpy(mpy_cross, src, name, dest):
    # -s はトレースバックに出るファイル名（.py の名前のままにしておく）
    cmd = [mpy_cross, "-s", name, "-o", str(dest)]
    if NATIVE.search(src.read_text(encoding="utf-8")):
        cmd.append("-march=xtensawin")
    cmd.append(str(src))
    subprocess.run(cmd, check=True)


def place(src, dest_root, rel, mpy_cross, compile_ok=True):
    """src を dest_root/rel に置き、.py なら .mpy にもコンパイルする。

    (files に載せるもの, debug_files に載せるもの) を返す。
    """
    dest = dest_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    source = {"path": rel, "sha256": sha256(src), "size": src.stat().st_size}
    if not (mpy_cross and compile_ok and rel.endswith(".py")):
        return source, source
    mrel = rel[:-3] + ".mpy"
    compile_mpy(mpy_cross, src, rel.rsplit("/", 1)[-1], dest_root / mrel)
    m = dest_root / mrel
    return {"path": mrel, "sha256": sha256(m), "size": m.stat().st_size}, source


def build_apps(out, mpy_cross):
    apps = []
    total = [0, 0]
    for app_dir in sorted((ROOT / "apps").iterdir()):
        if not (app_dir / "app.json").exists():
            continue
        app_id, meta, files = load_app(app_dir)
        if meta.get("builtin"):
            continue  # ファームに同梱するアプリは配信しない
        release, debug = [], []
        for f in files:
            r, d = place(app_dir / f["path"], out / "apps" / app_id, f["path"], mpy_cross)
            release.append(r)
            debug.append(d)
            if r is not d:
                total[0] += d["size"]
                total[1] += r["size"]
        # Pages のページ（web/ と、その場で作る clock-layouts-builtin.json）を、アプリの web/ にも入れる
        # （ファイルサーバーが端末から時計の配置の画面を出す）
        for name in meta.get("web_files", []):
            src = out / name
            if not src.exists():
                fail(f"{app_id}: web_files の {name} がありません")
            r, _ = place(src, out / "apps" / app_id, "web/" + name, mpy_cross)
            release.append(r)
            debug.append(r)
        entry = {"id": app_id}
        for key in ("name", "description", "version", "devices", "order", "icon", "kindle"):
            if key in meta:
                entry[key] = meta[key]
        entry["files"] = release
        if mpy_cross:
            entry["debug_files"] = debug
        apps.append(entry)
        print(f"app: {app_id} ({len(files)} files)")
    if mpy_cross:
        print(f"mpy: apps の .py {total[0]} -> .mpy {total[1]} bytes")
    index = {
        "format": 1,
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "apps": apps,
    }
    (out / "apps").mkdir(parents=True, exist_ok=True)
    (out / "apps" / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def build_device(out, version, mpy_cross):
    """端末の /flash に入るファイル（ランチャー本体と内蔵アプリ）を並べる。

    ファームには boot.py・main.py・installer.py しか入っておらず（firmware/overlay.sh）、残りは
    端末が初回起動時とアプリ同期でここから取ってくる。
    """
    files = []  # (/flash からの相対パス, 元ファイル)
    for name in DEVICE_BOOT:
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

    release, debug = [], []
    for rel, src in files:
        if not SAFE_PATH.match(rel):
            fail(f"ファイル名は ASCII にしてください: {rel}")
        r, d = place(src, out / "device", rel, mpy_cross, compile_ok=rel not in DEVICE_BOOT)
        release.append(r)
        debug.append(d)
    data = {"format": 1, "version": version, "files": release, "clean": clean}
    if mpy_cross:
        data["debug_files"] = debug
    (out / "device" / "files.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"device: {len(release)} files")


def build_firmware(out, fw_dir, version):
    info = {"version": version, "devices": {}}
    for dev, d in DEVICES.items():
        if d.get("firmware") is False:
            continue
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


def build_kindle(out, kindle_bin, kindle_fonts=None, kindle_dropbear=None):
    """Kindle の実行環境（kindle/ 以下）を並べる。アプリは apps/ のもの（devices に kindle）を同期アプリが入れる。"""
    if not kindle_bin or not kindle_bin.exists():
        print("kindle: なし（kindle/build.sh で micropython を作って --kindle-bin に渡す）")
        return
    k = ROOT / "kindle"
    files = [("micropython", kindle_bin), ("run.sh", k / "runtime" / "run.sh"),
             ("clocksaver.sh", k / "runtime" / "clocksaver.sh"), ("remote.sh", k / "runtime" / "remote.sh"),
             ("picsaver.sh", k / "runtime" / "picsaver.sh"), ("appsaver.sh", k / "runtime" / "appsaver.sh"),
             ("sync-run.sh", k / "runtime" / "sync-run.sh"), ("runtime/mp.sh", k / "runtime" / "mp.sh"),
             ("runtime/saver.sh", k / "runtime" / "saver.sh"), ("runtime/netwait.sh", k / "runtime" / "netwait.sh")]
    for p in sorted((k / "runtime").rglob("*")):
        # .sh は下のフォルダ（runtime/gb の btchip.sh・weather.sh など）のものだけ。runtime/ 直下の .sh は上で並べたもの
        sub_sh = p.suffix == ".sh" and p.parent != k / "runtime"
        if p.is_file() and (p.suffix == ".py" or sub_sh) and not any(part in SKIP for part in p.parts):
            files.append(("runtime/" + p.relative_to(k / "runtime").as_posix(), p))
    # リモート接続の SSH サーバー（kindle/build-dropbear.sh）。無ければ remote.sh は jobman などの dropbear を探す
    if kindle_dropbear and kindle_dropbear.exists():
        files.append(("bin/dropbearmulti", kindle_dropbear))
    else:
        print("kindle: dropbear なし（kindle/build-dropbear.sh で作って --kindle-dropbear に渡す）")
    # 描画の小物と文字を順に出す画面は M5Paper と同じもの。同期アプリの本の表紙は M5 の同期アプリと同じ絵
    files.append(("runtime/launcher/gfx.py", ROOT / "device" / "launcher" / "gfx.py"))
    files.append(("runtime/launcher/console.py", ROOT / "device" / "launcher" / "console.py"))
    files.append(("runtime/sync/icon.png", ROOT / "apps" / "sync" / "icon.png"))
    files.append(("runtime/icons/home.png", k / "runtime" / "icons" / "home.png"))  # 本棚の「M5 ランチャー」
    # なめらかな字（tools/make_kindle_fonts.py）。無ければ Kindle は点の字を拡大して描く
    if kindle_fonts and kindle_fonts.is_dir():
        for p in sorted(kindle_fonts.iterdir()):
            if p.suffix == ".vlw" or p.name == "OFL.txt":
                files.append(("fonts/" + p.name, p))
        # 時計セイバーの言葉の字体（tools/make_clock_fonts.py --scale 1.75 --out <kindle-fonts>/clock）
        clock = kindle_fonts / "clock"
        if clock.is_dir():
            for p in sorted(clock.iterdir()):
                if p.suffix in (".vlw", ".json", ".txt"):
                    files.append(("fonts/clock/" + p.name, p))
    else:
        print("kindle: 字体なし（tools/make_kindle_fonts.py で作って --kindle-fonts に渡す）")
    dest = out / "kindle"
    lines = []
    for rel, src in files:
        if not SAFE_PATH.match(rel):
            fail(f"ファイル名は ASCII にしてください: {rel}")
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / rel)
        lines.append(f"{sha256(src)} {src.stat().st_size} {rel}")
    (dest / "files.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy2(k / "install.sh", dest / "install.sh")
    shutil.copy2(k / "m5k_install.sh", dest / "m5k_install.sh")   # 初めて入れるとき USB で documents/ に置く（トップページの案内）
    print(f"kindle: {len(lines)} files")


# KPM のパッケージ（kindle/kpm/<id>/ の中身を、manifest.json を足して .kpkg にする）。版は入れ方を変えたときだけ上げる
KPM_PACKAGES = {
    "m5launcher": {"name": "M5 Launcher", "author": "haoling", "version": [1, 0, 0],
                   "description": "M5 ランチャーの実行環境を入れて、本棚に「M5 ランチャー」を置く（アプリはランチャーの「アプリの同期」で入れる）"},
}


def build_kpm(out):
    """KPM の配布元（manifest v2）を kpm/ に並べる。.kpkg は manifest.json とファイルを根に置いた tar.gz（KPM の kpm-helper.py と同じ）。"""
    import gzip
    import io
    import tarfile
    dest = out / "kpm"
    packages = {}
    for pid, meta in KPM_PACKAGES.items():
        src = ROOT / "kindle" / "kpm" / pid
        manifest = {"manifest_version": 2, "id": pid, "name": meta["name"], "author": meta["author"],
                    "description": meta["description"], "version": meta["version"], "dependencies": [],
                    "supported_platforms": ["kindlehf"]}
        ver = ".".join(str(v) for v in meta["version"])
        rel = f"packages/{pid}/artifacts/{pid}_{ver}_kindlehf.kpkg"
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            def add(name, data, mode):
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), mode, 0
                tar.addfile(info, io.BytesIO(data))
            add("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode(), 0o644)
            for p in sorted(src.iterdir()):
                if p.is_file():
                    add(p.name, p.read_bytes(), 0o755 if p.suffix == ".sh" else 0o644)
        (dest / rel).write_bytes(gzip.compress(buf.getvalue(), mtime=0))
        packages[pid] = {"name": meta["name"], "author": meta["author"], "description": meta["description"],
                         "artifacts": [{"url": rel, "version": meta["version"], "dependencies": [],
                                        "supported_platforms": ["kindlehf"]}]}
    repo = {"manifest_version": 2, "id": "haoling-m5", "name": "M5 Launcher",
            "description": "M5 ランチャー（haoling/m5-launcher）", "packages": packages}
    text = json.dumps(repo, ensure_ascii=False)
    for name in ("manifest.json", "manifest.v2.json"):
        (dest / name).write_text(text, encoding="utf-8")
    print(f"kpm: {len(packages)} packages")


def build_fonts(out, fonts_dir):
    if not fonts_dir or not (fonts_dir / "index.json").exists():
        print("fonts: なし（tools/make_shared_fonts.py で作って --fonts-dir に渡す）")
        return
    shutil.copytree(fonts_dir, out / "fonts")
    n = len(json.loads((fonts_dir / "index.json").read_text(encoding="utf-8"))["fonts"])
    print(f"fonts: 共通フォント {n} 個")


def build_clock_layouts(out):
    """時計の内蔵の配置を、M5Paper（540x960）と Kindle（720x960）の画面に合わせて書き出す。"""
    sys.path.insert(0, str(ROOT / "apps" / "clock"))
    try:
        import clock_layouts
    finally:
        sys.path.pop(0)
    data = {}
    for w, h in ((540, 960), (720, 960)):
        clock_layouts.set_screen(w, h)
        data["%dx%d" % (w, h)] = json.loads(clock_layouts.dumps_builtin())["layouts"]
    clock_layouts.set_screen(540, 960)
    (out / "clock-layouts-builtin.json").write_text(json.dumps(data, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site")
    ap.add_argument("--firmware-dir", help="core2.bin / paper.bin を置いたディレクトリ")
    ap.add_argument("--fonts-dir", help="tools/make_shared_fonts.py の出力（共通フォントと Noto）")
    ap.add_argument("--kindle-bin", help="kindle/build.sh で作った micropython（Kindle 用）")
    ap.add_argument("--kindle-dropbear", help="kindle/build-dropbear.sh で作った dropbearmulti（Kindle 用）")
    ap.add_argument("--kindle-fonts", help="tools/make_kindle_fonts.py の出力（Kindle 用の字体）")
    ap.add_argument("--pcpen-exe", help="windows/pcpen を dotnet build した M5PcPen.exe（M5PcPen（Kindle と PC）の Windows 側）")
    ap.add_argument("--version", default="dev")
    ap.add_argument("--mpy-cross", default="mpy-cross", help="mpy-cross のコマンド")
    ap.add_argument("--no-mpy", action="store_true", help=".mpy を作らず .py だけを配る")
    args = ap.parse_args()

    mpy_cross = None if args.no_mpy else find_mpy_cross(args.mpy_cross)
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)
    (out / ".nojekyll").write_text("")
    for name in ("m5-inbox-send.py", "m5book-convert.py"):
        shutil.copy2(ROOT / "tools" / name, out / name)
    build_clock_layouts(out)
    build_apps(out, mpy_cross)
    build_device(out, args.version, mpy_cross)
    build_firmware(out, Path(args.firmware_dir) if args.firmware_dir else None, args.version)
    build_fonts(out, Path(args.fonts_dir) if args.fonts_dir else None)
    build_kindle(out, Path(args.kindle_bin) if args.kindle_bin else None,
                 Path(args.kindle_fonts) if args.kindle_fonts else None,
                 Path(args.kindle_dropbear) if args.kindle_dropbear else None)
    build_kpm(out)
    (out / "pcpen").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "mac" / "pcpen" / "M5PcPen.swift", out / "pcpen" / "M5PcPen.swift")  # Mac 版（swift で動かす）
    if args.pcpen_exe:
        (out / "pcpen").mkdir(exist_ok=True)
        shutil.copy2(args.pcpen_exe, out / "pcpen" / "M5PcPen.exe")
        print("pcpen: M5PcPen.exe")


if __name__ == "__main__":
    main()
