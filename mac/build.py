"""Build a relocatable arm64 .app using the installed, locked local runtime."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import wave

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / ".build" / "macos"
BUILD.mkdir(exist_ok=True, parents=True)
NAME = "声音工作台"
IDENTIFIER = "local.voicestudio.mac"
MIN_OS = "27.0"  # Minimum set by the installed mlx-metal wheel.
FLAGS = ["-swift-version", "5", "-target", f"arm64-apple-macosx{MIN_OS}",
         "-module-cache-path", str(BUILD / "modules")]


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def clone(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    run("/bin/cp", "-cR", source, dest)


def runtime(dest, source=".runtime/venv"):
    # uv venv launchers are absolute symlinks. Build a real isolated prefix instead.
    py = ROOT / ".runtime/python/cpython-3.12-macos-aarch64-none"
    lib = Path("lib/python3.12")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "tests", "site-packages",
                                    "direct_url.json", "uv_cache.json", ".DS_Store", ".git",
                                    "*.wav", "*.ogg", "*.flac", "*.m4a", "*.mp3", "*.mp4")
    clone(py / "bin/python3.12", dest / "bin/python3.12")
    # The executable contains Python itself. The development libpython.dylib has
    # an absolute install name from uv and isn't linked by any packaged module.
    for dylib in (py / "lib").glob("libtcl*.dylib"):
        clone(dylib, dest / "lib" / dylib.name)
    shutil.copytree(py / lib, dest / lib, copy_function=shutil.copy, ignore=ignore)
    config = dest / lib / "_sysconfigdata__darwin_darwin.py"
    config.write_text(config.read_text().replace(str(py.resolve()), "@STUDIO_PREFIX@") +
                      "\nimport sys\nbuild_time_vars = {k: v.replace('@STUDIO_PREFIX@', sys.prefix) "
                      "if isinstance(v, str) else v for k, v in build_time_vars.items()}\n")
    packages = lib / "site-packages"
    shutil.copytree(ROOT / source / packages, dest / packages,
                    copy_function=shutil.copy, ignore=ignore)


def speech_assets(target):
    runtime(target/"env", ".runtime/sovits/env")
    src = ROOT / ".runtime/sovits"
    for line in (ROOT/"sovits/SHA256SUMS").read_text().splitlines():
        digest, rel = line.split(maxsplit=1)
        file = src/rel
        assert file.resolve().is_relative_to(src) and not file.is_symlink()
        assert rel.startswith(("repo/", "artifacts/")) and ".." not in Path(rel).parts
        assert file.suffix not in (".wav",".mp3",".aiff",".m4a",".flac",".safetensors")
        clone(file,target/rel)
        with (target/rel).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise RuntimeError(f"GPT-SoVITS checksum mismatch: {rel}")


def payload():
    stamp = hashlib.sha256((ROOT / "requirements.lock").read_bytes() +
                           (ROOT / "models/SHA256SUMS").read_bytes() +
                           (ROOT / "sovits/SHA256SUMS").read_bytes() +
                           (ROOT / "sovits/requirements.lock").read_bytes() +
                           Path(__file__).read_bytes().split(b"def payload():")[0]).hexdigest()[:16]
    cache = BUILD / ("assets-" + stamp)
    if cache.exists():
        return cache
    temp = Path(tempfile.mkdtemp(dir=BUILD, prefix="staging-"))
    runtime(temp / "python")
    speech_assets(temp / "core/.runtime/sovits")
    # Only the checked inventory is included. Never package recordings or the user's outputs.
    manifest = ROOT / "models/SHA256SUMS"
    for line in manifest.read_text().splitlines():
        digest, rel = line.split(maxsplit=1)
        source = ROOT / rel
        assert source.resolve().is_relative_to(ROOT / "models") and not source.is_symlink()
        target = temp / "core" / rel
        clone(source, target)
        with target.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise RuntimeError(f"Model checksum mismatch: {rel}")
    clone(manifest, temp / "core/models/SHA256SUMS")
    clone(ROOT / "requirements.lock", temp / "core/requirements.lock")
    temp.rename(cache)
    return cache


def bundle(test):
    cache = payload()
    release = Path(tempfile.mkdtemp(prefix="test-" if test else "release-", dir=BUILD))
    app = release / (NAME + ".app")
    contents = app / "Contents"
    binary = contents / "MacOS/VoiceStudio"
    binary.parent.mkdir(parents=True)
    resources = contents / "Resources"
    clone(cache, resources)
    resources.chmod(0o755)
    core = resources / "core"
    clone(ROOT / "app/server.py", core / "app/server.py")
    clone(HERE / "worker.py", core / "app/worker.py")
    for filename in ("boot.py", "speech.py", "engine.py", "tune.py", "profile_store.py",
                     "quality.py", "worker.py", "SHA256SUMS", "requirements.lock", "NOTICE.md"):
        clone(ROOT / "sovits" / filename, core / "sovits" / filename)
    for filename in ("delivery.py", "local_models.py", "voxcpm_say.py", "gsv_local.py"):
        rel = Path("voice-clone-tts/scripts") / filename
        clone(ROOT / rel, core / rel)
    web = resources / "web"
    web.mkdir()
    catalog = ROOT / "app/presets/catalog.json"
    clone(catalog, core / "app/presets/catalog.json")
    for key in json.loads(catalog.read_text(encoding="utf-8")):
        sample = catalog.parent / (key + ".wav")
        assert sample.resolve().parent == catalog.parent and not sample.is_symlink()
        with wave.open(str(sample), "rb") as audio:
            assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24000)
            assert 48000 <= audio.getnframes() <= 360000
        clone(sample, web / "presets" / sample.name)
    html = (ROOT / "app/index.html").read_text()
    csp = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
           "media-src 'self' blob:; base-uri 'none'; form-action 'none'; connect-src 'none'")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n'
                        f'<meta http-equiv="Content-Security-Policy" content="{csp}">')
    html = html.replace('href="/style.css"', 'href="style.css"')
    html = html.replace('<script defer src="/app.js"></script>',
        '<link rel="stylesheet" href="desktop.css">\n<script defer src="desktop.js"></script>\n'
        '<script defer src="app.js"></script>')
    (web / "index.html").write_text(html.replace("仅限本机访问", "音频仅在本机处理"))
    for path in ("app/app.js", "app/style.css", "mac/desktop.js", "mac/desktop.css"):
        clone(ROOT / path, web / Path(path).name)
    with (contents / "Info.plist").open("wb") as f:
        plistlib.dump(dict(
            CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundleExecutable=binary.name,
            CFBundleIdentifier=IDENTIFIER + (".test" if test else ""),
            CFBundlePackageType="APPL", CFBundleInfoDictionaryVersion="6.0",
            CFBundleShortVersionString="1.2.0", CFBundleVersion="4", CFBundleIconFile="Studio.icns",
            CFBundleDevelopmentRegion="zh_CN", CFBundleLocalizations=["zh_CN"],
            LSMinimumSystemVersion=MIN_OS, LSApplicationCategoryType="public.app-category.music",
            NSHighResolutionCapable=True, NSPrincipalClass="NSApplication",
            NSMicrophoneUsageDescription="点「开始录音」后录制最多 15 秒的参考声音。录音和语音合成都在本机完成。",
            NSDocumentsFolderUsageDescription="读取你选择的音色并把合成的 WAV 保存到成品文件夹。",
            NSHumanReadableCopyright="声音工作台 · VoxCPM 2 / Qwen3-TTS Base / GPT-SoVITS"
        ), f, sort_keys=True)
    icon = BUILD / "Studio.iconset"
    icon.mkdir(exist_ok=True)
    run("swiftc", *FLAGS, HERE / "icon.swift", "-o", BUILD / "draw-icon")
    run(BUILD / "draw-icon", icon)
    run("iconutil", "-c", "icns", icon, "-o", resources / "Studio.icns")
    flags = ["-D", "STUDIO_TEST", HERE / "Smoke.swift"] if test else ["-O"]
    run("swiftc", *FLAGS, *flags, HERE / "Studio.swift", HERE / "Engine.swift", "-o", binary)
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=1", app)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()
    print(payload() if args.prepare else bundle(args.test))
