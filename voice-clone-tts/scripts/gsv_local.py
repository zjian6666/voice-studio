"""Private adapter between the workbench and its separately packaged Torch environment."""
import atexit
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import wave

from delivery import segment_text

CORE = Path(__file__).resolve().parents[2]
BASE = CORE / ".runtime/sovits"
PYTHON = BASE / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python3.12")
SOURCE = CORE / "sovits"
sys.path.insert(0, str(SOURCE))
from profile_store import file_hash, install, lookup, profile_file

VERSIONS = {"v5":"V5 Turbo", "v2":"V2 Pro Plus"}
READINGS = {"natural":"跟随原声", "bright":"轻快口播", "warm":"舒缓叙述", "clear":"清晰讲解"}
INVENTORY = [
    "repo/GPT_SoVITS/text/G2PWModel/g2pW.onnx", "artifacts/s1v3.ckpt",
    "artifacts/chinese-hubert-base/pytorch_model.bin",
    "artifacts/chinese-roberta-wwm-ext-large/pytorch_model.bin",
    "artifacts/sv/pretrained_eres2netv2w24s4ep4.ckpt",
    "artifacts/v2Pro/s2Gv2ProPlus.pth", "artifacts/gsv-v5-pretrained/s2Gv5turbo.pth",
    "artifacts/gsv-v5-pretrained/vocoder.pth", "artifacts/sensevoice/model.int8.onnx",
    "artifacts/sensevoice/tokens.txt",
]
_process = None
_lock = threading.RLock()


def ready():
    return PYTHON.is_file() and (SOURCE / "worker.py").is_file() and all((BASE / path).is_file() for path in INVENTORY)


def shutdown():
    global _process
    with _lock:
        proc, _process = _process, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=4)
        proc.stdout.close()


atexit.register(shutdown)


def request(job, progress):
    global _process
    if not ready():
        raise ValueError("GPT-SoVITS 文件不完整，请重新安装本地客户端。")
    with _lock:
        if job["op"] != "asr":
            from local_models import unload
            unload()
        if _process is None or _process.poll() is not None:
            shutdown()
            env = dict(HOME=os.environ.get("HOME", "/tmp"), TMPDIR=tempfile.gettempdir(),
                       PATH="/usr/bin:/bin", LANG="en_US.UTF-8")
            if os.name == "nt":
                env = {k: v for k, v in os.environ.items() if k.upper() in {
                    "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
                    "APPDATA", "PROGRAMFILES", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"
                }}
                env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
            _process = subprocess.Popen(
                [str(PYTHON), "-I","-X","utf8","-B","-u","-W","ignore",str(SOURCE / "worker.py")],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", env=env, cwd=str(SOURCE), close_fds=True)
        try:
            _process.stdin.write(json.dumps(job, ensure_ascii=False)+"\n")
            _process.stdin.flush()
            while True:
                event = json.loads(_process.stdout.readline(65536))
                if "progress" in event:
                    progress(event["progress"], event["done"], event["total"])
                    continue
                if "error" in event:
                    raise ValueError(event["error"])
                return event["result"]
        except (OSError, json.JSONDecodeError, KeyError):
            shutdown()
            raise ValueError("本地声音引擎已退出，请重试或换段较短的录音。") from None


def clip(path, text=""):
    return {"path":str(Path(path).resolve()), "text":text}


def transcribe(ref, progress):
    return request(dict(op="asr", ref=clip(ref)), progress)["text"]


def fit(folder, samples, progress, scratch, recording=None):
    ref = folder / "ref.wav"
    digest = file_hash(ref)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        dest = Path(temp)/"weights.safetensors"
        request(dict(op="train", samples=samples, output=str(dest), digest=digest,
                     recording=str(recording) if recording else ""), progress)
        return install(folder, dest, digest)


def render(text, reference, transcript, progress, *, variant="v5", reading="natural",
           seed=None, review=True, pack=None, tuned=None, personal=True):
    if variant not in VERSIONS or reading not in READINGS:
        raise ValueError("请选择支持的版本和朗读节奏。")
    progress("正在加载 GPT-SoVITS")
    job = dict(op="generate", ref=clip(reference, transcript), variant=variant, reading=reading,
               seed=seed if seed is not None else secrets.randbits(31), review=review,
               parts=segment_text(text, limit=52), personal=personal)
    if pack is not None:
        info = lookup(pack) or {}
        modes = info.get("variants",{})
        if tuned is None:
            tuned = modes.get(variant, False)
        if tuned and variant not in modes:
            raise ValueError("此音色暂无对应的微调文件，请切回原版。")
        if tuned:
            job.update(profile=str(profile_file(pack)), digest=file_hash(pack/"ref.wav"))
    elif tuned:
        raise ValueError("请先选择已微调的个人音色。")
    with tempfile.TemporaryDirectory(dir=Path(reference).parent) as temp:
        output = Path(temp)/"out.wav"
        info = request(dict(job, output=str(output)), progress)
        with wave.open(str(output), "rb") as f:
            if (f.getframerate() != (48000 if variant == "v5" else 32000)
                or f.getsampwidth() != 2 or f.getnchannels() != 1 or not f.getnframes()):
                raise ValueError("语音文件格式无效。")
        return output.read_bytes(), info
