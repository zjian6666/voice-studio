"""Exercise the local recording importer using the two public studio narrator fixtures.

Run from the project root with .runtime/venv/bin/python -B mac/check_reading.py.
Pass an .app path to use its own engine, decoders and WebKit assets. No microphone.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("app", type=Path, nargs="?")
parser.add_argument("--check-audio", type=Path)
args = parser.parse_args()
resources = args.app.resolve() / "Contents/Resources" if args.app else None
core = resources / "core" if resources else ROOT
runtime = core / ".runtime/sovits/env/bin"
script = ROOT / "一分钟情绪录音稿.txt"
fixtures = [("young_f", "natural", 1120), ("mature_m", "warm", 1225)]


def verify(path):
    sys.path.insert(0, str(core / "sovits"))
    from speech import labeled_training, UserError, _context_candidate
    import numpy as np

    def clean(text):
        return re.sub(r"[^\u3400-\u9fff0-9A-Za-z]", "", text).replace("5点", "五点")

    parts = labeled_training(path, 15, lambda *_: None)
    assert 2 <= len(parts) <= 15
    assert all(rate == 24000 and 3 <= len(x)/rate <= 10 and np.isfinite(x).all()
               for x, rate, _ in parts)
    assert clean("".join(s for _, _, s in parts)) == clean(script.read_text())
    try:
        labeled_training(path, 1, lambda *_: None)
    except UserError:
        pass
    else:
        raise AssertionError("Expected the segment budget to be enforced")
    assert _context_candidate("我在这里等你今天下午3点", "我在这里等你今天下午5点") is None
    short = "明天早餐一起出去吃包子吧"
    changed = "明天早餐一起出去吃饺子吧"
    assert _context_candidate(short, changed) == changed
    assert _context_candidate(short, changed+"明天早餐一起出去吃丸子吧") is None
    assert _context_candidate(short, "明天早餐一起出去吃饭团吧") is None
    print("PASS: normalized script, bounded segments, clip budget", len(parts), "segments")


def check():
    sys.path.insert(0, str(core / "voice-clone-tts/scripts"))
    import voxcpm_say as vox
    from html import unescape
    template = (resources/"web/index.html" if resources else ROOT/"app/index.html").read_text()
    sheet = template.split('class="readSheet"', 1)[1].split('</div>', 1)[0]
    lines = [unescape(v) for v in re.findall(r"<span>(.*?)</span>", sheet)]
    assert len(lines) == 8 and lines == script.read_text().strip().split('\n\n')
    print("PASS: all eight passages in the interface match the script", flush=True)
    interpreter = runtime/("python3.12" if resources else "python")
    with tempfile.TemporaryDirectory() as directory:
        dest = Path(directory)/"converted.wav"
        import gsv_local as gsv
        samples = resources / "web/presets" if resources else ROOT / "app/presets"
        catalog = json.loads((core / "app/presets/catalog.json").read_text(encoding="utf-8"))
        for preset, style, seed in fixtures:
            orig = samples / (preset + ".wav")
            sample = Path(directory) / "input.wav"
            sample.write_bytes(orig.read_bytes())
            before = hashlib.sha256(orig.read_bytes()).digest()
            audio, _ = gsv.render(script.read_text().strip(), sample, catalog[preset]["text"],
                                  lambda *_: None, reading=style, seed=seed, personal=False)
            take = Path(directory) / "take.wav"
            take.write_bytes(audio)
            seconds = vox.prepare_clip(take, dest, training=True)
            assert 15 <= seconds <= 90
            command = [interpreter, "-I", "-B", Path(__file__).resolve()]
            if args.app:
                command.append(args.app.resolve())
            subprocess.run([*command, "--check-audio", dest], check=True)
            assert before == hashlib.sha256(orig.read_bytes()).digest()
    print("PASS: synthetic fixtures intact")


if __name__ == "__main__":
    verify(args.check_audio.resolve()) if args.check_audio else check()
