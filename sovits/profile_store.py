"""Private speaker profiles. No pickle, transcript, or raw speech in a profile."""
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import uuid

ID = "gsv-8f885756-v1"
LIMIT = 4 * 1024 * 1024
NAME = "voice.safetensors"


def file_hash(ref):
    with Path(ref).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_profile(file, digest):
    file = Path(file)
    if file.is_symlink() or not file.is_file() or not 8 < file.stat().st_size <= LIMIT:
        raise ValueError("微调文件大小异常。")
    with file.open("rb") as src:
        size = struct.unpack("<Q", src.read(8))[0]
        if not 1 < size < 32768:
            raise ValueError("微调文件格式有误。")
        meta = json.loads(src.read(size))["__metadata__"]
    if meta.get("format") != ID or meta.get("ref") != digest:
        raise ValueError("微调文件与这段录音不匹配。")
    info = json.loads(meta["report"])
    options = info["variants"]
    if (type(info["seconds"]) not in (int,float) or not 0 < info["seconds"] < 170
        or type(info["clips"]) is not int or not 1 <= info["clips"] <= 16
        or not isinstance(options, dict) or not options or set(options) - {"v2","v5"}):
        raise ValueError("微调信息无效。")
    for variant, option in options.items():
        permitted = {"head", "flow" if variant == "v5" else "acoustic"}
        if (not isinstance(option,dict) or not isinstance(option.get("keys"),list) or not option["keys"]
                or set(option["keys"])-permitted or type(option.get("use")) is not bool):
            raise ValueError("微调模型类型不匹配。")
    return info


def profile_file(folder):
    return Path(folder) / ".sovits" / NAME


def lookup(folder):
    path = profile_file(folder)
    if path.parent.is_symlink() or not path.is_file():
        return None
    try:
        info = check_profile(path, file_hash(Path(folder) / "ref.wav"))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, struct.error):
        return None
    return dict(seconds=info["seconds"], clips=info["clips"],
                variants={v: item["use"] for v, item in info["variants"].items()})


def install(folder, source, digest):
    folder = Path(folder)
    path = profile_file(folder)
    if (folder.is_symlink() or (folder / "ref.wav").is_symlink() or path.parent.is_symlink()
            or path.is_symlink() or digest != file_hash(folder / "ref.wav")):
        raise ValueError("录音在微调过程中已更改，已保留原来的音色。")
    check_profile(source, digest)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".work-", dir=path.parent) as temp:
        new = Path(temp)/NAME
        new.write_bytes(Path(source).read_bytes())
        new.chmod(0o600)
        check_profile(new, digest)
        if path.is_file():
            # Save the previous adapter before an explicit retraining. Never overwrite the reference.
            backup = path.with_name("previous-"+uuid.uuid4().hex[:10]+".safetensors")
            try:
                os.link(path, backup)
            except OSError:
                # exFAT and some network-free removable drives lack hard links.
                import shutil
                shutil.copyfile(path, backup)
        os.replace(new, path)
    return lookup(folder)
