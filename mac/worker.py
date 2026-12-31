"""One privately connected synthesis process per desktop app. No HTTP listener."""
import json
import os
from pathlib import Path
import sys

# Reserve stdout for the line protocol, including when MLX prints from C++.
wire = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import server

library, scratch = map(Path, sys.argv[1:])
server.vox.VOICES = library / "音色"
server.vox.OUT = library / "成品"
server.SAMPLES = Path(__file__).resolve().parents[2] / "web/presets"
server.SCRATCH = scratch
os.environ["HF_HOME"] = str(scratch / "hf")


def handle(msg):
    op = msg["op"]
    if op == "info":
        return server.app_info()
    if op == "status":
        with server.LOCK:
            return server.STATE.copy()
    if op in ("transcribe", "saveVoice", "train", "voiceSample"):
        return server.submit_voice(op, msg["body"])
    if op in ("preview", "generate"):
        return server.submit(msg["body"], preview=op == "preview")
    raise ValueError("此操作不可用。")


for line in sys.stdin:
    try:
        result = handle(json.loads(line))
    except ValueError as exc:
        result = {"error": str(exc)[:350]}
    except OSError:
        result = {"error": "无法读写资料文件夹，请在「文件」菜单中重新选择。"}
    except Exception:
        result = {"error": "处理失败，请重新打开声音工作台。"}
    wire.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
    del line, result

# Regular interpreter teardown also runs the cleanup registered by MLX dependencies.
server.POOL.shutdown(wait=True, cancel_futures=True)
