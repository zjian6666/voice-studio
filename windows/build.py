"""Build a standalone x64 Windows GUI on Windows or another Go build host."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LAUNCHER = HERE / "launcher"
GO_FILES = ("go.mod", "main_windows.go", "platform_other.go", "setup.go", "studio.go",
            "studio_test.go", "install_windows_test.go", "desktop.manifest", "ui/index.html", "ui/setup.css", "ui/setup.js", "ui/studio.ico")
RUNTIME = {
    "app": "app.js index.html server.py style.css presets/catalog.json presets/SHA256SUMS",
    "voice-clone-tts/scripts": "delivery.py gsv_local.py local_models.py torch_backend.py voxcpm_say.py",
    "sovits": "boot.py engine.py prepare_vendor.py profile_store.py quality.py speech.py tune.py worker.py NOTICE.md SHA256SUMS",
    "tools": "assets.py",
    "windows": "validate.py SHA256SUMS base.lock torch.lock engines.lock sovits.lock",
}
PRESETS = {f"{group}_{gender}" for group in ("young", "mature", "news", "senior") for gender in "mf"}


def safe(path):
    if path.is_symlink() or not path.is_file() or path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError(f"Unsafe build input: {path.name}")
    return path.read_bytes()


def inputs():
    files = {f"{d}/{n}": safe(ROOT/d/n) for d, names in RUNTIME.items() for n in names.split()}
    keys = set(json.loads(files["app/presets/catalog.json"]))
    hashes = dict(reversed(line.split()) for line in files["app/presets/SHA256SUMS"].decode().splitlines())
    if keys != PRESETS:
        raise ValueError("Unexpected preset list")
    for preset in sorted(keys):
        name = f"app/presets/{preset}.wav"
        files[name] = safe(ROOT / name)
        if hashlib.sha256(files[name]).hexdigest() != hashes[name]:
            raise ValueError(f"Changed reference audio: {name}")
    go_root = Path(subprocess.check_output(["go", "env", "GOROOT"], text=True).strip())
    files["licenses/Go.txt"] = (go_root / "LICENSE").read_bytes()
    return files


def archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, contents in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, contents, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buffer.getvalue()


def validate_pe(raw):
    pe = struct.unpack_from("<I", raw, 0x3c)[0]
    read = lambda offset: struct.unpack_from("<H", raw, pe + offset)[0]
    if (raw[:2] != b"MZ" or raw[pe:pe+4] != b"PE\0\0" or read(4) != 0x8664
            or read(24) != 0x20b or read(24 + 68) != 2 or b".rsrc\0" not in raw):
        raise ValueError("Expected a Windows x64 GUI executable with a resource section")


def build(out):
    if not shutil.which("go") or not shutil.which("rsrc"):
        raise SystemExit("Install Go and github.com/akavel/rsrc@v0.10.2 and put both on PATH.")
    data = inputs()
    version = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', (LAUNCHER / "setup.go").read_text(encoding="utf-8")).group(1)
    out.mkdir(parents=True, exist_ok=True)
    exe = out / "VoiceStudio.exe"
    with tempfile.TemporaryDirectory() as td:
        project = Path(td)
        for name in GO_FILES:
            dest = project / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(safe(LAUNCHER / name))
        (project / "payload.zip").write_bytes(archive(data))
        (project / "payload.go").write_text('package main\nimport _ "embed"\n//go:embed payload.zip\n'
                                             'var payload []byte\nfunc init(){bundle=payload}\n', encoding="utf-8")
        env = dict(os.environ, GOWORK="off", CGO_ENABLED="0", GOFLAGS="")
        subprocess.run(["go", "test", "-v", "-timeout=60m", "-count=1", "./..."], cwd=project, env=env, check=True)
        subprocess.run(["rsrc", "-arch", "amd64", "-ico", "ui/studio.ico", "-manifest", "desktop.manifest",
                        "-o", "rsrc_windows_amd64.syso"], cwd=project, check=True)
        env.update(GOOS="windows", GOARCH="amd64", GOAMD64="v1")
        subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w -H=windowsgui -buildid=",
                        "-o", str(project / exe.name), "."], env=env, cwd=project, check=True)
        raw = (project / exe.name).read_bytes()
        validate_pe(raw)
        if archive(data) not in raw:
            raise ValueError("Missing embedded payload")
    exe.write_bytes(raw)
    package = out / f"VoiceStudio-{version}-windows-x64.zip"
    package.write_bytes(archive({exe.name: raw, "Go-LICENSE.txt": data["licenses/Go.txt"],
                                 "README.txt": safe(HERE / "QUICKSTART.txt")}))
    records = [hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name for p in (package, exe)]
    (out / "SHA256SUMS.txt").write_text("\n".join(records) + "\n", encoding="utf-8", newline="\n")
    print(f"Bundled {len(data)} allowlisted files")
    print("\n".join(records))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / ".build/windows")
    build(parser.parse_args().output.resolve())
