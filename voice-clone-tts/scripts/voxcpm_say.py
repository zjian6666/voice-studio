#!/usr/bin/env python3
"""Voice Studio command-line entry point. Local input and output only."""
import argparse
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave
from local_models import LANGUAGES, MODELS, QWEN, SOVITS, VOX, TORCH, get_model
from delivery import LEVELS, STYLES, instruction, segment_text

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO.parent
LIBRARY = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "VoiceStudio" if os.name == "nt" else ROOT
VOICES = LIBRARY / "音色"
OUT = LIBRARY / "成品"
PYTHON = ROOT / ".runtime/venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CHUNK_LIMIT = 120
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                  DO_NOT_TRACK="1", HF_HOME=str(ROOT / ".runtime" / "hf"),
                  TOKENIZERS_PARALLELISM="false", PYTHONNOUSERSITE="1")
os.umask(0o077)


def split_text(text, limit=CHUNK_LIMIT):
    return [phrase for phrase, _ in segment_text(text, limit=limit)]


def join_wavs(wavs, gap_s=0.25, gaps=None):
    """Join mono PCM16 renders without resampling or adding a leading pause."""
    import numpy as np
    import soundfile as sf

    if not wavs:
        raise ValueError("没有可拼接的音频。")
    stream = io.BytesIO()
    with sf.SoundFile(io.BytesIO(wavs[0])) as first:
        rate = first.samplerate
    with sf.SoundFile(stream, mode="w", format="WAV", subtype="PCM_16", channels=1, samplerate=rate) as out:
        for index, payload in enumerate(wavs):
            audio, hz = sf.read(io.BytesIO(payload), dtype="int16")
            if audio.ndim != 1 or hz != rate:
                raise ValueError("各段音频的声道数或采样率不一致。")
            if index:
                seconds = gaps[index] if gaps is not None else gap_s
                out.write(np.zeros(round(seconds * rate), dtype="int16"))
            out.write(audio)
    return stream.getvalue()


def prepare_clip(source: Path, dest: Path, rate=24000, *, training=False):
    """Convert a local media file to a validated mono PCM reference or training take."""
    import imageio_ffmpeg
    import numpy as np
    import soundfile as sf
    if not source.is_file():
        raise ValueError("找不到参考录音，请录一段声音或指定录音文件。")
    if source.stat().st_size > 30 * 1024 * 1024:
        raise ValueError("参考录音过大，请选用 30 MB 以内的音频。")
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run([ff, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,aac,aiff,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,caf",
        "-i", str(source.resolve()), "-map", "0:a:0", "-vn", "-t", "91" if training else "16",
        "-ac", "1", "-ar", str(rate), "-f", "f32le", "pipe:1"],
        capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode or not proc.stdout:
        raise ValueError("无法读取音频，请重新录音或导入 WAV、M4A、MP3 文件。")
    x = np.frombuffer(proc.stdout, dtype="<f4")
    if training:
        if not 14.95 <= x.size / rate <= 90.05:
            raise ValueError("补充长录音需为 15–90 秒，建议准备约一分钟的独白。")
    elif not 2 <= x.size / rate <= 15.1:
        raise ValueError("录音需要 2–15 秒，建议用 5–10 秒的连续独白。")
    if not np.isfinite(x).all() or np.max(np.abs(x)) < 0.005 or np.std(x) < 0.0007:
        raise ValueError("录音几乎没有声音，请检查麦克风或靠近一些重新录。")
    # Remove long quiet edges only. Keep breaths and natural pauses within the phrase.
    peak = float(np.max(np.abs(x)))
    active = np.flatnonzero(np.abs(x) > max(0.002, peak * 0.018))
    x = x[max(0, active[0] - round(rate * 0.14)):active[-1] + round(rate * 0.16)]
    if training and len(x) < 10*rate:
        raise ValueError("去除前后静音后可用内容不足，请换一段较长的独白。")
    if len(x) < rate:
        raise ValueError("有效人声太短，请完整读完一两句话。")
    sf.write(str(dest), x * min(8.0, 0.9 / peak), rate, subtype="PCM_16")
    return len(x) / rate


def render(text, reference, transcript="", control="", progress=lambda *args: None, *,
           style=None, level="natural", seed=None, engine=VOX, language="auto",
           version="v5", reading="natural", pack=None):
    """Render with the requested local model. Do not pass VoxCPM directions to Base."""
    import numpy as np
    import soundfile as sf
    if not text.strip():
        raise ValueError("请填写要合成的文稿。")
    if engine not in MODELS or language not in LANGUAGES:
        raise ValueError("模型或朗读语言无效。")
    if engine == SOVITS:
        from gsv_local import render as speak
        return speak(text, reference, transcript, progress, variant=version, reading=reading,
                     seed=seed, pack=pack)[0]
    qwen = engine == QWEN
    if qwen:
        control = ""
    elif style is not None:
        control = instruction(style, level, control)
    else:
        control = re.sub(r"[()（）\r\n]+", "，", control).strip(" ，,")
    gaps = None
    if qwen or control or seed is not None:
        chunks, gaps = zip(*segment_text(text))
    else:
        chunks = split_text(text.strip())
    label = MODELS[engine]["label"]
    progress(f"正在加载 {label}", 0, len(chunks))
    model = get_model(engine)
    if seed is not None:
        if TORCH:
            import torch
            torch.manual_seed(seed)
        else:
            import mlx.core as mx
            mx.random.seed(seed)
    opts = {"ref_audio": str(reference)}
    if qwen:
        # Supplying None, not an empty string, selects speaker-embedding-only cloning.
        opts.update(ref_text=transcript.strip() or None, lang_code=language, verbose=False)
    else:
        opts.update(cfg_value=2.0, inference_timesteps=10)
        if control:
            opts["instruct"] = control
        elif transcript.strip():
            opts.update(prompt_audio=str(reference), prompt_text=transcript.strip())
    clips = []
    try:
        for i, part in enumerate(chunks, 1):
            progress(f"正在合成第 {i} / {len(chunks)} 段", i - 1, len(chunks))
            limit = min(550, max(72, len(part)*4+24)) * (2 if qwen else 1)
            result = next(model.generate(text=part, max_tokens=limit, **opts), None)
            if result is None:
                raise RuntimeError(f"第 {i} 段没有生成语音，请检查文稿和录音原话。")
            samples = np.asarray(result.audio, dtype=np.float32).reshape(-1)
            if not len(samples) or not np.isfinite(samples).all() or float(np.std(samples)) < 0.0001:
                raise RuntimeError("合成声音异常，请尝试更清晰的参考录音或调整文稿。")
            if (qwen and result.token_count >= limit) or (not qwen and len(samples) >= limit * 7680):
                raise RuntimeError(f"第 {i} 段生成时间过长，请检查录音原话，分成短句再试。")
            buf = io.BytesIO()
            sf.write(buf, samples / max(1.0, float(np.max(np.abs(samples))) / 0.98),
                     result.sample_rate, format="WAV", subtype="PCM_16")
            clips.append(buf.getvalue())
    finally:
        # Keep reference text and acoustic codes scoped to this job, not future users/takes.
        if qwen:
            getattr(model, "_icl_cache", {}).clear()
    progress("正在保存音频", len(chunks), len(chunks))
    return join_wavs(clips, gaps=gaps) if len(clips) > 1 else clips[0]


def pack_prompt(folder):
    file = folder / "prompt.txt"
    prompt = file.read_text(encoding="utf-8-sig").strip() if file.is_file() and not file.is_symlink() and file.stat().st_size <= 8192 else ""
    return "" if "把参考音频的原话写在这里" in prompt else prompt


def main():
    ap = argparse.ArgumentParser(description="VoxCPM 2 / Qwen3-TTS Base / GPT-SoVITS · 离线声音克隆")
    ap.add_argument("--model", choices=MODELS, default=VOX)
    ap.add_argument("--version", choices=["v5","v2"], default="v5", help="GPT-SoVITS 版本")
    ap.add_argument("--reading", choices=["natural","bright","warm","clear"], default="natural")
    ap.add_argument("--language", choices=LANGUAGES, default="auto", help="Qwen3 朗读语言")
    ap.add_argument("--text", required=True, help="要合成的新文稿")
    ap.add_argument("--out", required=True, type=Path, help="成品 WAV 路径")
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--voice", default="", help="本地音色包名称")
    source.add_argument("--ref", type=Path, help="本地参考音频")
    ap.add_argument("--prompt-text", default="", help="参考录音原话")
    ap.add_argument("--mode", choices=["ultimate", "control"])
    ap.add_argument("--style", choices=STYLES, help="聊天、口播、温暖、讲解或原声")
    ap.add_argument("--level", choices=LEVELS, default="natural", help="语气表现力")
    ap.add_argument("--control", default="", help="语气描述")
    args = ap.parse_args()
    folder = REPO / "reference"
    if args.voice:
        if Path(args.voice).name != args.voice or args.voice in (".", ".."):
            ap.error("请输入音色名称。")
        folder = VOICES / args.voice
        if not folder.is_dir():
            folder = REPO / "voices" / args.voice
    ref = args.ref or (folder / "ref.wav")
    prompt = args.prompt_text.strip() or (pack_prompt(folder) if not args.ref else "")
    if not ref.is_file():
        ap.error("没有找到参考音频。请使用本地页面录音，或通过 --ref 指定录音文件。")
    expressive = (args.style and args.style != "original") or args.control.strip()
    if args.model in (QWEN, SOVITS) and expressive:
        ap.error("所选模型跟随录音，不支持 VoxCPM 的语气指令。")
    if (args.mode == "ultimate" or args.style == "original") and expressive:
        ap.error("跟随原声与语气控制不能同时使用，请选择一种。")
    if args.mode == "ultimate" and not prompt:
        ap.error("高相似度模式需要 --prompt-text 录音原话。仅用音频时请选择 --mode control。")
    if args.out.suffix.lower() != ".wav":
        args.out = args.out.with_suffix(".wav")
    if args.out.resolve() == ref.resolve():
        ap.error("输出路径不能与参考录音相同。")
    with tempfile.TemporaryDirectory(dir=ROOT / ".runtime") as tmp:
        clean = Path(tmp) / "ref.wav"
        prepare_clip(ref, clean)
        wav = render(args.text, clean, "" if args.mode == "control" else prompt,
                     args.control, lambda msg, *_: print(msg, file=sys.stderr),
                     style=args.style, level=args.level, engine=args.model, language=args.language,
                     version=args.version, reading=args.reading, pack=folder if args.voice else None)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    args.out.write_bytes(wav)
    print("saved:", args.out.resolve(), len(wav))


if __name__ == "__main__":
    if PYTHON.is_file() and Path(sys.prefix).resolve() != PYTHON.parent.parent.resolve():
        os.execv(str(PYTHON), [str(PYTHON), __file__, *sys.argv[1:]])
    try:
        main()
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
