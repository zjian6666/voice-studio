"""Private GPT-SoVITS runtime. Import before importing any model library."""
import os
from pathlib import Path
import sys
import tempfile

CORE = Path(__file__).resolve().parents[1]
INSTALL = CORE / ".runtime/sovits"
REPO = INSTALL / "repo"
MODELS = INSTALL / "artifacts"
BERT = MODELS / "chinese-roberta-wwm-ext-large"
ASR = MODELS / "sensevoice"
os.umask(0o077)
_cache = tempfile.TemporaryDirectory(prefix="VoiceStudio-CPU-")
os.environ.update(
    HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
    HF_HUB_DISABLE_IMPLICIT_TOKEN="1", HF_HOME=_cache.name, DO_NOT_TRACK="1",
    TOKENIZERS_PARALLELISM="false", USE_TF="0", USE_FLAX="0", TQDM_DISABLE="1",
    NUMBA_CACHE_DIR=_cache.name, MPLCONFIGDIR=_cache.name, bert_path=str(BERT),
    PYTORCH_ENABLE_MPS_FALLBACK="1", OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="1",
    version="v2",
)
def _offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr", "socket.sendto", "urllib.Request"}:
        raise PermissionError("声音引擎仅支持离线运行")

sys.addaudithook(_offline)
os.chdir(REPO)
sys.path.extend(str(REPO / p) for p in (".", "GPT_SoVITS", "GPT_SoVITS/eres2net"))


if os.name == "nt":
    # The upstream Mandarin frontend expects jieba-fast, which needs a compiler.
    # Only its segmentation and POS APIs are used. Provide the pure Python equivalents.
    import jieba
    import jieba.posseg
    jieba.dt.tmp_dir = _cache.name
    sys.modules.update({"jieba_fast": jieba, "jieba_fast.posseg": jieba.posseg})


class UserError(Exception):
    """Only intentionally written error messages may leave the engine."""
