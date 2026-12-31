"""No network, microphone, model downloads or private library needed. Python 3.12."""
import ast
import hashlib
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tools"))
import assets
import server
from delivery import segment_text, instruction


class RepositoryTest(unittest.TestCase):
    def test_presets(self):
        catalog = server.PRESETS
        self.assertEqual(len(catalog), 8)
        items = {
            line.split()[1]: line.split()[0] for line in
            (ROOT / "app/presets/SHA256SUMS").read_text(encoding="utf-8").splitlines()}
        self.assertEqual(set(items), {"app/presets/" + k + ".wav" for k in catalog})
        for name, key in items.items():
            self.assertEqual(assets.digest(ROOT / name), key)
            with wave.open(str(ROOT / name), "rb") as audio:
                self.assertEqual(audio.getparams()[:3], (1, 2, 24000))
                self.assertTrue(3 <= audio.getnframes() / 24000 <= 10)
                self.assertTrue(any(audio.readframes(audio.getnframes())))
        self.assertTrue(all(p["text"] for p in catalog.values()))

    def test_inventory(self):
        for target, count in (("mac", 121), ("windows", 117)):
            items = assets.inventory(target, assets.NAMES)
            self.assertEqual(len(items), count)
            self.assertEqual(len(assets.inventory(target, ("sovits",))), 101)
            for name, sha in items.items():
                self.assertRegex(sha, r"^[0-9a-f]{64}$")
                for mirror in (True, False):
                    value = assets.source(name, mirror)
                    self.assertTrue(value.startswith("https://") or value in assets.ARCHIVES)
            self.assertFalse(any(name.endswith(".wav") for name in items))

    def test_no_network_on_check(self):
        with tempfile.TemporaryDirectory() as td, patch.object(assets, "fetch") as fetch:
            base = Path(td)
            files = {"models/sample/test": hashlib.sha256(b"good").hexdigest()}
            with self.assertRaises(FileNotFoundError):
                assets.install(base, files)
            original = base / "models/sample/test"
            original.parent.mkdir(parents=True)
            original.write_bytes(b"keep this")
            with self.assertRaises(ValueError):
                assets.install(base, files, download=True)
            self.assertEqual(original.read_bytes(), b"keep this")
            fetch.assert_not_called()
            with self.assertRaises(ValueError):
                assets.destination(base, "../outside")

    def test_segmenting_and_directions(self):
        parts = segment_text("这是第一段。\n\n" + "这是一个美丽的早晨。" * 12, 52)
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(0 < len(text) <= 52 for text, _ in parts))
        self.assertGreater(parts[1][1], parts[0][1])
        self.assertEqual(instruction("original", "natural", "ignore"), "")
        self.assertIn("轻快", instruction("video", "natural"))

    def test_invalid_requests(self):
        for bad in (dict(preset="../x"), dict(preset="young_m", audio="test"),
                    dict(preset="young_f", remember=True), dict(preset="young_f", seed=-1),
                    dict(preset="mature_f", model="cloud"), dict(preset="young_f", text="x" * 3001)):
            with self.assertRaises(ValueError):
                server.submit({"text": "Test", **bad})
        with self.assertRaises(ValueError):
            server.submit_voice("train", {"voice": "a", "extra": ["a"]})

    def test_library_separation(self):
        with tempfile.TemporaryDirectory() as td, patch.object(server.vox, "VOICES", Path(td)):
            self.assertEqual(server.voices(), {})
            preset = ROOT / "app/presets/young_f.wav"
            name = server.save_voice(preset, "fixture")
            self.assertTrue(server.voices()[name].is_relative_to(td))
            self.assertEqual(server.vox.pack_prompt(server.voices()[name]), "fixture")
            self.assertEqual(server.gsv.lookup(server.voices()[name]), None)
            self.assertEqual(server.voices()[name].joinpath("ref.wav").read_bytes(), preset.read_bytes())

    def test_docs(self):
        for file in [ROOT / "README.md", ROOT / "README.en.md", *sorted((ROOT / "docs").glob("*.md"))]:
            body = file.read_text(encoding="utf-8")
            self.assertGreater(len(body), 2000)
            for href in re.findall(r"\]\(([^)]+)\)", body):
                if not href.startswith(("https://", "http://", "#")):
                    self.assertTrue((file.parent / href).is_file(), href)
        for rel in ("app", "sovits", "mac", "tools", "voice-clone-tts/scripts", "windows"):
            for path in (ROOT / rel).glob("*.py"):
                ast.parse(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
