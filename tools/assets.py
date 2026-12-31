"""Install allowlisted model files. No network is used unless --download is explicit."""
import argparse
from collections import defaultdict
from contextlib import closing
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sovits"))
from prepare_vendor import patch

GSV = "6d51ffceafbf240145619af4c92408a6e54b7924"
GSV_WEIGHTS = "8f8857563c040d542de108a2c18b0425abd6c9c5"
MODELS = {
    "VoxCPM2-bf16": ("voxcpm", "mlx-community/VoxCPM2-bf16", "a7fb80d9056983135a54ca3f71fcc5a637ccddf5"),
    "Qwen3-TTS-12Hz-1.7B-Base-bf16": ("qwen3", "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16",
                                     "a6eb4f68e4b056f1215157bb696209bc82a6db48"),
    "VoxCPM2": ("voxcpm", "openbmb/VoxCPM2", "7936080b41163874f38610f46f438e2c0757f9fd"),
    "Qwen3-TTS-12Hz-1.7B-Base": ("qwen3", "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                                "fd4b254389122332181a7c3db7f27e918eec64e3"),
}
ASR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
ARCHIVES = {
    "code": ("https://codeload.github.com/RVC-Boss/GPT-SoVITS/zip/" + GSV, None),
    "g2pw": ("https://www.modelscope.cn/models/XXXXRT/GPT-SoVITS-Pretrained/resolve/master/G2PWModel.zip",
             "46292be0374a49308069233cd5c147ae4c41806558e4781a2467a31a4d8099da"),
    "asr": ("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/" + ASR_NAME + ".tar.bz2",
            "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e"),
}
NAMES = ("voxcpm", "qwen3", "sovits")
SPEECH = ".runtime/sovits/"


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def manifest(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        sha, name = line.split(maxsplit=1)
        rel = PurePosixPath(name)
        if (not re.fullmatch("[0-9a-f]{64}", sha) or rel.is_absolute() or ".." in rel.parts
                or "\\" in name or ":" in name or name in result
                or not name.startswith(("repo/", "artifacts/", "models/"))):
            raise ValueError(f"Invalid manifest entry: {name}")
        result[name] = sha
    if not result:
        raise ValueError(f"Empty manifest: {path.name}")
    return result


def inventory(platform, selection):
    entries = {}
    if set(selection) - {"sovits"}:
        folder = "models" if platform == "mac" else "windows"
        for name, sha in manifest(ROOT / folder / "SHA256SUMS").items():
            if MODELS[name.split("/")[1]][0] in selection:
                entries[name] = sha
    if "sovits" in selection:
        for name, sha in manifest(ROOT / "sovits/SHA256SUMS").items():
            entries[SPEECH + name] = sha
    return entries


def destination(root, name):
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Unsafe path: {name}")
    return path


def source(name, mirror=False):
    host = "hf-mirror.com" if mirror else "huggingface.co"
    if name.startswith("models/"):
        _, directory, rel = name.split("/", 2)
        _, repo, revision = MODELS[directory]
        if mirror and not directory.endswith("-bf16"):
            return f"https://www.modelscope.cn/models/{repo}/resolve/master/{quote(rel)}"
        return f"https://{host}/{repo}/resolve/{revision}/{quote(rel)}"
    rel = name.removeprefix(SPEECH)
    if rel.startswith("repo/GPT_SoVITS/text/G2PWModel/"):
        return "g2pw"
    if rel.startswith("repo/"):
        return "code"
    if rel == "artifacts/sensevoice/SENSE_LICENSE.md":
        return "https://www.modelscope.cn/models/iic/SenseVoiceSmall/resolve/master/MODEL_LICENSE.md"
    if rel.startswith("artifacts/sensevoice/"):
        if mirror:
            return ("https://www.modelscope.cn/models/burgess123/sherpa-onnx-SenseVoice-Small-onnx/"
                    "resolve/master/" + PurePosixPath(rel).name)
        return "asr"
    return f"https://{host}/lj1995/GPT-SoVITS/resolve/{GSV_WEIGHTS}/" + quote(rel.removeprefix("artifacts/"))


def fetch(url, path, expected):
    """Resume interrupted transfers and reject unverified bytes before installation."""
    curl = str(Path(os.environ["SystemRoot"]) / "System32/curl.exe") if os.name == "nt" else "/usr/bin/curl"
    if expected and path.is_file() and digest(path) == expected:
        return
    for attempt in range(2):
        resume = ["--continue-at", "-"] if path.is_file() and path.stat().st_size else []
        proc = subprocess.run([curl, "-q", "-fLsS", "--proto", "=https", "--connect-timeout", "25",
                               "--retry", "2", "--speed-limit", "1024", "--speed-time", "75",
                               *resume, "-o", str(path), url])
        if proc.returncode:
            if not attempt and resume and proc.returncode in (22, 33, 36):
                path.unlink(missing_ok=True)
                continue
            raise RuntimeError(f"Download failed ({proc.returncode}). Re-run to resume.")
        if expected is None or digest(path) == expected:
            return
        path.unlink()
    raise RuntimeError("SHA-256 mismatch. Check the source or choose another download route.")


def unpack(group, archive, names, work):
    """Select known files only. Never extract archive paths to disk directly."""
    def copy(reader, name):
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with closing(reader), target.open("xb") as stream:
            shutil.copyfileobj(reader, stream)

    if group == "asr":
        by_file = {Path(name).name: name for name in names}
        with tarfile.open(archive, "r|bz2") as bundle:
            for entry in bundle:
                name = by_file.get(PurePosixPath(entry.name).name)
                if name and entry.isfile():
                    copy(bundle.extractfile(entry), name)
    else:
        with zipfile.ZipFile(archive) as bundle:
            for name in names:
                if group == "code":
                    member = f"GPT-SoVITS-{GSV}/" + name.removeprefix(SPEECH + "repo/")
                else:
                    member, = [item for item in bundle.namelist() if PurePosixPath(item).name == Path(name).name]
                entry = bundle.getinfo(member)
                if entry.file_size > (30 if group == "code" else 1024) * 1024**2:
                    raise ValueError("Archive entry exceeds the size limit")
                copy(bundle.open(entry), name)
    if group == "code":
        patch(work / SPEECH / "repo/GPT_SoVITS")
    for name, expected in names.items():
        if digest(work / name) != expected:
            raise ValueError(f"Archive checksum mismatch: {name}")


def copy_checked(src, dest, expected):
    if not src.is_file() or src.is_symlink():
        raise FileNotFoundError(f"Missing input: {src.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "data"
        shutil.copyfile(src, staged)
        if digest(staged) != expected:
            raise ValueError(f"SHA-256 mismatch: {dest.name}")
        staged.replace(dest)


def install(root, entries, *, download=False, offline=None, mirror=False):
    missing = {}
    for name, sha in entries.items():
        dest = destination(root, name)
        if dest.exists():
            if not dest.is_file() or digest(dest) != sha:
                raise ValueError(f"Existing file failed verification. Move it aside before retrying: {name}")
        else:
            missing[name] = sha
    if missing and not download and offline is None:
        raise FileNotFoundError(f"Missing {len(missing)} file(s), starting with {next(iter(missing))}")
    if offline is not None:
        for name, sha in missing.items():
            print("Import", name, flush=True)
            copy_checked(destination(offline, name), destination(root, name), sha)
    elif download and missing:
        cache = destination(root, ".runtime/downloads")
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        groups = defaultdict(dict)
        for name, sha in missing.items():
            key = source(name, mirror)
            if key in ARCHIVES:
                groups[key][name] = sha
                continue
            print("Download", name, flush=True)
            dest = destination(root, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = destination(cache, sha + ".part")
            fetch(key, part, sha)
            part.replace(dest)
        for key, group in groups.items():
            print("Download", key, flush=True)
            url, checksum = ARCHIVES[key]
            archive = destination(cache, (checksum or GSV) + ".part")
            # A partial repair of the patched frontend needs both source files.
            selected = {n: h for n, h in entries.items() if source(n) == key}
            if key == "code":
                archive.unlink(missing_ok=True)
            fetch(url, archive, checksum)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                unpack(key, archive, selected, Path(tmp))
                for name in group:
                    dest = destination(root, name)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    (Path(tmp) / name).replace(dest)
            archive.unlink()
    print(f"Verified {len(entries)} files (SHA-256)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=["mac", "windows"], default="windows" if os.name == "nt" else "mac")
    parser.add_argument("--models", choices=NAMES, nargs="+", default=NAMES)
    parser.add_argument("--mirror", action="store_true", help="Use ModelScope and hf-mirror for model downloads")
    op = parser.add_mutually_exclusive_group()
    op.add_argument("--check", action="store_true", help="Verify only (default)")
    op.add_argument("--download", action="store_true", help="Fetch missing public files")
    op.add_argument("--from-dir", type=Path, help="Offline import from an existing prepared checkout")
    op.add_argument("--from-app", type=Path, help="Import model files only from a trusted macOS app")
    args = parser.parse_args()
    offline = args.from_dir
    if args.from_app:
        if args.platform != "mac":
            parser.error("The Mac MLX files cannot be used for Windows inference")
        offline = args.from_app / "Contents/Resources/core"
    if args.mirror and not args.download:
        parser.error("--mirror requires --download")
    install(ROOT, inventory(args.platform, args.models), download=args.download, offline=offline, mirror=args.mirror)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile, tarfile.TarError) as exc:
        sys.exit(str(exc))
