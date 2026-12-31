"""Offline smoke test of the installed app. Uses only the prepared synthetic fixture."""
import base64
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

app = Path(sys.argv[1]).resolve()
resources = app / "Contents/Resources"
reference = Path(__file__).resolve().parents[1] / "app/presets/mature_m.wav"
fixture = json.loads(reference.with_name("catalog.json").read_text(encoding="utf-8"))["mature_m"]
with tempfile.TemporaryDirectory() as directory:
    temp = Path(directory)
    for sub in ("成品", "音色", "scratch"):
        (temp / sub).mkdir()
    proc = subprocess.Popen([resources / "python/bin/python3.12", "-I", "-B", "-u",
        resources / "core/app/worker.py", temp, temp / "scratch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=temp,
        env={"PATH":"/usr/bin:/bin:/usr/sbin:/sbin", "HOME":str(temp),
             "TMPDIR":str(temp / "scratch"), "LANG":"en_US.UTF-8", "HF_HUB_OFFLINE":"1"})

    def call(op, **body):
        proc.stdin.write((json.dumps(dict(op=op, body=body), ensure_ascii=False) + "\n").encode())
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        assert "error" not in result, result.get("error")
        return result

    try:
        settings = call("info")
        assert all(m["ready"] for m in settings["models"].values())
        assert not settings["voices"]
        assert len(settings["presets"]) == 8
        for key in settings["presets"]:
            local = resources / "web/presets" / (key + ".wav")
            original = Path(__file__).resolve().parents[1] / "app/presets" / local.name
            assert local.read_bytes() == original.read_bytes()
        builtin = call("preview", model="voxcpm", comparison="models", style="original",
                       language="chinese", preset="young_f", text="你好，今天想听一个新故事吗？")
        for role, hz in [("original", 48000), ("styled", 24000)]:
            with wave.open(io.BytesIO(base64.b64decode(builtin[role]))) as audio:
                assert audio.getframerate() == hz and audio.getnframes() > hz // 2
                assert any(audio.readframes(audio.getnframes()))
        print("PASS: eight packaged samples match the catalog, built-in voice across both engines")
        pair = call("preview", model="voxcpm", comparison="models", style="chat", level="natural",
                    text="你好，欢迎使用声音工作台。", audio=base64.b64encode(reference.read_bytes()).decode(),
                    prompt=fixture["text"])
        for role, hz in [("original", 48000), ("styled", 24000)]:
            with wave.open(io.BytesIO(base64.b64decode(pair[role]))) as audio:
                assert audio.getframerate() == hz and audio.getnframes() > hz // 2
                assert audio.getsampwidth() == 2 and audio.getnchannels() == 1
                assert any(audio.readframes(audio.getnframes()))
                print(role, hz, "Hz", round(audio.getnframes() / hz, 2), "s")
        assert set(settings["models"]) == {"voxcpm","qwen3","sovits"}
        sample = base64.b64encode((resources/"web/presets/mature_f.wav").read_bytes()).decode()
        recognized = call("transcribe", audio=sample)["text"]
        assert "河面" in recognized
        for version,rate in [("v5",48000),("v2",32000)]:
            preview = call("preview", model="sovits", variant=version, against="qwen3",
                           comparison="models", preset="young_f", style="original",
                           text="今天，我们一起去公园散步吧。", language="chinese")
            assert preview["pair"]==["qwen3","sovits"]
            with wave.open(io.BytesIO(base64.b64decode(preview["styled"]))) as wav:
                assert wav.getframerate()==rate and wav.getnframes()>rate and wav.getsampwidth()==2
                assert any(wav.readframes(wav.getnframes()))
        print("PASS: offline ASR and both GPT-SoVITS sample rates")
        assert call("status")["phase"] == "idle"
        assert not any((temp / "成品").iterdir()) and not any((temp / "音色").iterdir())
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait()
            raise
    assert proc.returncode == 0
    print("PASS: installed worker and three model previews, no library changes, clean shutdown")
