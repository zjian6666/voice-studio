"""Build-time inventory for the pinned, read-only GPT-SoVITS distribution."""
from pathlib import Path
import hashlib

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/".runtime/sovits"
GSV = BASE/"repo/GPT_SoVITS"
assets = {
    's1v3.ckpt', 'v2Pro/s2Gv2ProPlus.pth', 'sv/pretrained_eres2netv2w24s4ep4.ckpt',
    'gsv-v5-pretrained/vocoder.pth', 'gsv-v5-pretrained/s2Gv5turbo.pth',
    'chinese-roberta-wwm-ext-large/config.json', 'chinese-roberta-wwm-ext-large/tokenizer.json',
    'chinese-roberta-wwm-ext-large/pytorch_model.bin', 'chinese-hubert-base/config.json',
    'chinese-hubert-base/preprocessor_config.json', 'chinese-hubert-base/pytorch_model.bin',
    'sensevoice/model.int8.onnx', 'sensevoice/tokens.txt', 'sensevoice/SENSE_LICENSE.md'
}
files = [BASE / "artifacts" / item for item in assets] + [BASE / "repo/LICENSE"]
for key in ("AR","eres2net","f5_tts","module","text"):
    for p in (GSV / key).rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        if key == "text":
            if not (p.parent.name in ("G2PWModel","g2pw","zh_normalization")
                    or p.name in {"__init__.py","cleaner.py","chinese2.py","symbols.py","symbols2.py",
                                  "tone_sandhi.py","opencpop-strict.txt"}):
                continue
        if p.suffix == ".py" or (key == "text" and p.suffix in {".onnx", ".json", ".rep", ".txt"}):
            files.append(p)

if __name__ == "__main__":
    records = []
    for p in sorted(files):
        assert p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(BASE)
        with p.open("rb") as f:
            records.append(hashlib.file_digest(f, "sha256").hexdigest() + "  " + str(p.relative_to(BASE)))
    (HERE/"SHA256SUMS").write_text("\n".join(records) + "\n")
    print("Inventory files",len(records))
