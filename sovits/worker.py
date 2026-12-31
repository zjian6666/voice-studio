"""Isolated CPU/Metal worker. Parent and child exchange messages over private pipes only."""
import json
import os
from pathlib import Path
import sys
import threading

wire = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from boot import UserError
from speech import labeled_training, read_clip, transcript
from profile_store import ID, check_profile

active = None
parent = os.getppid()


def watch():
    while not threading.Event().wait(2):
        if os.getppid() != parent:
            os._exit(0)


def report(message, done=0, total=1):
    wire.write(json.dumps(dict(progress=message, done=done, total=total))+"\n")


def release():
    global active
    if active is not None:
        active = None
        import gc
        import torch
        gc.collect()
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()


def transcribed(sample):
    x, sr = read_clip(sample["path"])
    return x, sr, transcript(x, sr, sample.get("text",""))


def fit(job):
    release()
    from safetensors.torch import save_file
    from tune import train_all
    from quality import comparison
    report("正在核对参考录音")
    samples = [transcribed(s) for s in job["samples"]]
    if job.get("recording"):
        report("正在识别句尾和停顿")
        samples.extend(labeled_training(job["recording"], 16-len(samples), report))
    changes, info, models = train_all(samples, report)
    report("正在用新文稿复核微调效果")
    options = comparison(models, changes, report)
    if not options:
        raise UserError("微调后未通过音色或读音复核，已保留原版。建议补充同一人的不同录音再试。")
    info["variants"] = options
    chosen = {key for option in options.values() for key in option["keys"]}
    save_file({k: v.contiguous() for k,v in changes.items() if k in chosen}, job["output"],
              metadata={"format":ID, "ref":job["digest"], "report":json.dumps(info, allow_nan=False)})
    return dict(ok=True)


def produce(job):
    global active
    from engine import Engine, torch
    from quality import render
    from safetensors.torch import load_file
    variant = job["variant"]
    profile = job.get("profile")
    delta = {}
    if profile:
        try:
            info = check_profile(profile, job["digest"])
            selected = info["variants"][variant]["keys"]
            tensors = load_file(profile)
            delta = {key: tensors[key] for key in selected}
        except Exception:
            raise UserError("个人微调文件未能加载。请切回原版或重新微调。") from None
    report("正在准备参考原话" if job["ref"].get("text") else "正在本机识别原话")
    sample = transcribed(job["ref"])
    use_metal = variant == "v5" and torch.backends.mps.is_available()
    for device in (["mps","cpu"] if use_metal else ["cpu"]):
        try:
            if active is None or active.variant != variant or active.device != device:
                release()
                active = Engine(variant, device)
            report("正在提取音色特征")
            prompt = active.prepare(*sample)
            return render(active, prompt, job["parts"], job["output"], job["reading"],
                          job["review"], job["seed"], delta, report, personal=job["personal"])
        except RuntimeError:
            if device != "mps":
                raise
            release()
            report("已切换到 CPU，正在重新合成")


def handle(job):
    op = job["op"]
    if op == "asr":
        return {"text": transcribed(job["ref"])[2]}
    if op == "train":
        return fit(job)
    if op == "generate":
        return produce(job)
    raise UserError("未识别的本机操作。")


if __name__ == "__main__":
    threading.Thread(target=watch, daemon=True).start()
    for line in sys.stdin:
        try:
            response = {"result":handle(json.loads(line))}
        except UserError as e:
            response = {"error":str(e)}
        except Exception as e:
            # Third-party exceptions may contain the user's text. Do not echo them.
            response = {"error":"本地声音引擎未能完成处理，请检查参考录音和文稿。", "kind":type(e).__name__}
        wire.write(json.dumps(response,ensure_ascii=False,separators=(",",":"))+"\n")
        del line, response
