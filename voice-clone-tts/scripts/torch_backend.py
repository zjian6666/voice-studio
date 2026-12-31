"""Local PyTorch equivalents of the two MLX renderers, used by the Windows client."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

from local_models import VOX, QWEN

_guard = threading.local()


def _audit(event, args):
    if getattr(_guard, "active", False) and event in {
        "socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
        "socket.sendto", "urllib.Request",
    }:
        raise PermissionError("语音生成仅允许本地模型。")


sys.addaudithook(_audit)


@contextmanager
def local_only():
    before = getattr(_guard, "active", False)
    _guard.active = True
    try:
        yield
    finally:
        _guard.active = before


def _vox_prompt(model, reference, transcript):
    """Encode a normalized local WAV for the VoxCPM 2 prompt-cache API.

    Use SoundFile and soxr directly. Loading the general-purpose audio reader
    for the first time can start a Numba compiler alongside the resident model.
    Keep the reference and continuation aligned at opposite ends of each patch.
    """
    import numpy as np
    import soundfile as sf
    import soxr
    import torch

    samples, hz = sf.read(reference, dtype="float32")
    if samples.ndim != 1 or not samples.size or not np.isfinite(samples).all():
        raise ValueError("请使用有效的单声道参考录音。")
    encoder = model.audio_vae
    rate = encoder.sample_rate
    if hz != rate:
        length = (len(samples) * rate + hz - 1) // hz
        samples = soxr.resample(samples, hz, rate, quality="HQ")[:length]
        if len(samples) < length:
            samples = np.pad(samples, (0, length - len(samples)))
    extra = -len(samples) % (model.patch_size * encoder.chunk_size)

    def encode(left):
        padded = np.pad(samples, (extra, 0) if left else (0, extra))
        x = torch.from_numpy(padded).to(model.device).reshape(1, -1)
        frames = encoder.encode(x, rate)[0].cpu().transpose(0, 1)
        return frames.unflatten(0, (-1, model.patch_size))

    features = encode(False)
    cache = {"mode": "reference", "ref_audio_feat": features}
    if transcript:
        cache.update(mode="ref_continuation", prompt_text=transcript,
                     audio_feat=encode(True) if extra else features)
    return cache


class LocalTorch:
    @local_only()
    def __init__(self, name, directory):
        import torch
        torch.set_num_threads(min(6, os.cpu_count() or 4))
        self.name = name
        device = "cuda" if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else "cpu"
        self.device = device
        path = str(directory.resolve(strict=True))
        if name == VOX:
            from voxcpm import VoxCPM
            self.model = VoxCPM(voxcpm_model_path=path, enable_denoiser=False,
                                zipenhancer_model_path=None, optimize=False, device=device)
            self.sample_rate = self.model.tts_model.sample_rate
            if self.sample_rate != 48000:
                raise ValueError("请安装 VoxCPM 2 的 48 kHz 版本。")
        elif name == QWEN:
            from qwen_tts import Qwen3TTSModel
            self.model = Qwen3TTSModel.from_pretrained(
                path, local_files_only=True, device_map=device, attn_implementation="sdpa",
                dtype=torch.bfloat16 if device == "cuda" else torch.float32)
            if self.model.model.tts_model_type != "base":
                raise ValueError("声音克隆需要 Qwen3-TTS Base。")
            self.sample_rate = 24000
        else:
            raise ValueError("未识别的模型。")

    def generate(self, *, text, max_tokens, ref_audio, **options):
        import torch
        ref = str(Path(ref_audio).resolve(strict=True))
        with local_only(), torch.no_grad():
            if self.name == VOX:
                instruction = options.get("instruct")
                line = f"({instruction}){text}" if instruction else text
                model = self.model.tts_model
                prompt = _vox_prompt(model, ref, None if instruction else options.get("prompt_text"))
                wav, _, _ = model.generate_with_prompt_cache(
                    target_text=" ".join(line.split()), prompt_cache=prompt, max_len=max_tokens,
                    cfg_value=options["cfg_value"], inference_timesteps=options["inference_timesteps"],
                    retry_badcase=True)
                audio = wav.squeeze(0).cpu().numpy()
                rate = self.sample_rate
                count = len(audio) // 7680
            else:
                import soundfile as sf
                # Pass decoded PCM. The upstream string API can also accept URLs.
                pcm, hz = sf.read(ref, dtype="float32")
                transcript = options.get("ref_text")
                clips, rate = self.model.generate_voice_clone(
                    text=text, language=options.get("lang_code", "auto").capitalize(),
                    ref_audio=(pcm, hz), ref_text=transcript, x_vector_only_mode=not transcript,
                    max_new_tokens=max_tokens, non_streaming_mode=True)
                audio = clips[0]
                count = int(len(audio) * 12 / rate)
            if rate != self.sample_rate:
                raise ValueError("声音模型输出的采样率不匹配。")
        yield SimpleNamespace(audio=audio, sample_rate=rate, token_count=count)
