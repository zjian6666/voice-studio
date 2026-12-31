"""Local, allowlisted speech models. Inference is serialized by the server."""
import gc
import os
from pathlib import Path

TORCH = os.name == "nt" or os.environ.get("VOICE_STUDIO_BACKEND") == "torch"
BASE = Path(__file__).resolve().parents[2] / "models"
VOX = "voxcpm"
QWEN = "qwen3"
SOVITS = "sovits"
MODELS = {
    VOX: dict(label="VoxCPM 2", rate=48000, prefix="VoxCPM",
              directory="VoxCPM2-bf16",
              files=("model-00001.safetensors", "model-00002.safetensors", "tokenizer.json")),
    QWEN: dict(label="Qwen3-TTS · Base", rate=24000, prefix="Qwen3-TTS-Base",
               directory="Qwen3-TTS-12Hz-1.7B-Base-bf16",
               files=("model.safetensors", "vocab.json", "merges.txt", "tokenizer_config.json",
                      "speech_tokenizer/model.safetensors", "speech_tokenizer/config.json")),
    SOVITS: dict(label="GPT-SoVITS", rate=48000, prefix="GPT-SoVITS"),
}
if TORCH:
    MODELS[VOX].update(directory="VoxCPM2", files=("audiovae.pth", "model.safetensors", "tokenizer.json",
                        "special_tokens_map.json", "tokenizer_config.json"))
    MODELS[QWEN].update(directory="Qwen3-TTS-12Hz-1.7B-Base",
                        files=MODELS[QWEN]["files"] + ("generation_config.json", "preprocessor_config.json",
                                                       "speech_tokenizer/preprocessor_config.json"))
LANGUAGES = {
    "auto": "自动识别", "chinese": "中文", "english": "英语", "japanese": "日语",
    "korean": "韩语", "german": "德语", "french": "法语", "russian": "俄语",
    "spanish": "西班牙语", "portuguese": "葡萄牙语", "italian": "意大利语",
}
_resident = None
_name = None


def ready(name):
    if os.name == "nt" and (selection := os.environ.get("VOICE_STUDIO_MODELS")):
        if name not in selection.split(","):
            return False
    if name == SOVITS:
        from gsv_local import ready as available
        return available()
    spec = MODELS[name]
    path = BASE / spec["directory"]
    return all((path / file).is_file() for file in ("config.json", *spec["files"]))


def options():
    return {key: dict(label=spec["label"], rate=spec["rate"], ready=ready(key))
            for key, spec in MODELS.items()}


def unload():
    global _name, _resident
    if _resident is not None:
        _name = _resident = None
        gc.collect()
        if not TORCH:
            import mlx.core as mx
            mx.clear_cache()
        else:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()


def get_model(name=VOX):
    global _name, _resident
    if not isinstance(name, str) or name not in MODELS:
        raise ValueError("请选择已安装的模型。")
    if name == SOVITS:
        raise ValueError("GPT-SoVITS 由独立的本地引擎加载。")
    from gsv_local import shutdown
    shutdown()
    if name == _name and _resident is not None:
        return _resident
    spec = MODELS[name]
    if not ready(name):
        raise RuntimeError(f'{spec["label"]} 的本地文件不完整。请检查 models/{spec["directory"]}。')
    unload()
    if TORCH:
        from torch_backend import LocalTorch
        _resident = LocalTorch(name, BASE / spec["directory"])
        _name = name
        return _resident
    from mlx_audio.tts import load_model
    model = load_model(str(BASE / spec["directory"]))
    if model.tokenizer is None or model.sample_rate != spec["rate"]:
        raise RuntimeError(f'{spec["label"]} 加载失败，请检查模型配置。')
    if name == QWEN:
        if (model.config.tts_model_type != "base" or model.speaker_encoder is None
                or model.speech_tokenizer is None or not model.speech_tokenizer.has_encoder):
            raise RuntimeError("Qwen3-TTS Base 缺少声音克隆所需的语音编码器。")
    _name, _resident = name, model
    return model
