"""Synthesize the same new line using every local presenter and all three engines."""
import sys
import tempfile
import time
import wave
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import server

def check(destination):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        server.SCRATCH = base
        server.vox.VOICES = base / "音色"
        server.vox.OUT = base / "成品"
        for path in (server.vox.VOICES, server.vox.OUT):
            path.mkdir()
        available = server.app_info()["presets"]
        assert len(available) == len(server.PRESETS) == 8
        body = dict(preset="young_f", text="今天，我们来聊聊，怎么把一个故事讲得更精彩。",
                    style="original", language="chinese", seed=1225)
        for bad in ({"preset":"../young_m"}, {"preset":{}}, {"remember":True}, {"voice":"my voice"},
                    {"audio":"bad"}, {"prompt":"personal text"}):
            try:
                server.submit({**body, **bad})
            except ValueError:
                continue
            raise AssertionError(f"Not rejected: {bad}")
        for model, hz in [(server.VOX, 48000), (server.QWEN, 24000), (server.SOVITS, 48000), (server.SOVITS, 32000)]:
            for preset, sample in available.items():
                server.submit({**body, "model":model, "preset":preset, "variant":"v2" if hz==32000 else "v5"})
                while True:
                    with server.LOCK:
                        state = server.STATE.copy()
                    if state["phase"] != "busy":
                        break
                    time.sleep(.1)
                assert state["phase"] == "done" and state["preset"] == preset, state
                assert not state["voice"] and not any(server.vox.VOICES.iterdir())
                assert sample["label"] in state["file"] and server.OUTPUT_PATH.fullmatch("/audio/" + state["file"])
                path = server.vox.OUT / state["file"]
                with wave.open(str(path)) as wav:
                    assert wav.getframerate() == hz and wav.getnframes() > hz
                    assert any(wav.readframes(wav.getnframes()))
                if destination:
                    out = destination / (model+"-v2" if hz==32000 else model) / f"{preset}.wav"
                    out.parent.mkdir(exist_ok=True, parents=True)
                    out.write_bytes(path.read_bytes())
                print(model, preset, hz, state["duration"], flush=True)
        print("PASS: all preset / engine combinations, isolated from personal voices")

if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
