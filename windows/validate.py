"""Smoke tests for the offline Windows environments. No personal data or network."""
import os
import sys
import subprocess


def validate(name):
    os.environ.update(TRANSFORMERS_OFFLINE="1", HF_HUB_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    if name == "base":
        import imageio_ffmpeg
        import numpy
        import soundfile
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-version"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if "WAV" not in soundfile.available_formats():
            raise RuntimeError("Missing WAV support")
    elif name == "voxcpm":
        from voxcpm import VoxCPM
        from voxcpm.model.voxcpm2 import VoxCPM2Model
    elif name == "qwen3":
        from qwen_tts import Qwen3TTSModel
    elif name == "sovits":
        import torch
        import torchaudio
        import onnxruntime
        import sherpa_onnx
        import jieba.posseg
        from transformers import BertForMaskedLM
        if not hasattr(sherpa_onnx.OfflineRecognizer, "from_sense_voice"):
            raise RuntimeError("SenseVoice is not supported by sherpa-onnx")
    else:
        raise ValueError("Unknown engine")
    print("Verified runtime", name)


if __name__ == "__main__":
    validate(sys.argv[1])
