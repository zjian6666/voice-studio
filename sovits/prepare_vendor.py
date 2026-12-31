"""Remove remote lookups and runtime dictionary writes from the pinned frontend."""
from pathlib import Path


def patch(base):
    api = base / "text/g2pw/onnx_api.py"
    s = api.read_text(encoding="utf-8")
    if "def download_and_decompress(" in s:
        s = s[:s.index("def download_and_decompress(")] + s[s.index("class _G2PWBaseOnnxConverter:"):]
        s = s.replace("import zipfile\n", "").replace("import requests\n", "")
        s = s.replace("download_and_decompress(model_dir)", "model_dir")
        s = s.replace("AutoTokenizer.from_pretrained(self.model_source)", "AutoTokenizer.from_pretrained(self.model_source, local_files_only=True)")
        api.write_text(s, encoding="utf-8", newline="\n")

    g2pw = base / "text/g2pw/g2pw.py"
    s = g2pw.read_text(encoding="utf-8")
    if "def cache_dict(" in s:
        s = s[:s.index("def cache_dict(")] + s[s.index("def read_dict("):]
        s = s[:s.index("def get_file_md5(")] + s[s.index("class G2PWPinyin"):]
        s = s.replace("import hashlib\nimport pickle", "from ast import literal_eval")
        s = s.replace("= eval(value_str.strip())", "= literal_eval(value_str.strip())")
        s = s.replace("pp_dict = get_dict()", "pp_dict = read_dict()")
        g2pw.write_text(s, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    patch(Path(__file__).resolve().parents[1] / ".runtime/sovits/repo/GPT_SoVITS")
