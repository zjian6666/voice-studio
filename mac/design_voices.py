"""Reproduce the synthetic announcer references with VoxCPM 2, without any voice input."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice-clone-tts/scripts"))
import voxcpm_say as vox

# IDs are stable across app and web updates. Only the final mono clips ship with the client.
YOUNG = "你有没有发现？有时候，换一个小习惯，就能让一整天都不一样。"
MATURE = "傍晚的风吹过河面，沿岸的灯一盏盏亮了起来。我们慢慢走，刚好赶上日落。"
NEWS = "今天上午，滨江公园正式开放。全长三公里的步道，串起了沿途的六处观景台。"
SENIOR = "小时候，院子里有一棵桂花树。每到秋天，一推开窗，就能闻到那股香味。"

# key, display label, character, example text, direction, seed
VOICES = (
    ("young_m", "青年男声", "清爽 · 活力", YOUNG, "二十岁左右的青年男声，清澈明亮，普通话，阳光有朝气，像和朋友聊天一样自然，有笑意，语调轻快", 73),
    ("young_f", "青年女声", "明快 · 亲切", YOUNG, "二十多岁的年轻女性，普通话，嗓音明亮清甜，青春有活力，笑着向朋友分享，口齿清晰，语调生动", 165),
    ("mature_m", "成熟男声", "低沉 · 磁性", MATURE, "四十岁的成熟男声，标准普通话，低沉浑厚有磁性，略带沙哑，语调平稳，放松地讲述，语速适中", 1240),
    ("mature_f", "成熟女声", "温柔 · 知性", MATURE, "三十五岁的成熟女声，标准普通话，音色温润，知性优雅，像深夜电台主播，轻柔自然，娓娓道来", 2559),
    ("news_m", "新闻男声", "浑厚 · 有力", NEWS, "专业的男性新闻播音员，标准普通话，嗓音洪亮浑厚，中气十足，字正腔圆，严谨有力的新闻播报，节奏明快", 441),
    ("news_f", "新闻女声", "清晰 · 干练", NEWS, "专业的女性新闻主播，标准普通话，吐字清晰，嗓音明亮饱满，端庄自信，标准新闻播报，节奏干练利落", 2784),
    ("senior_m", "长者男声", "醇厚 · 从容", SENIOR, "七十多岁老爷爷的声音，苍老沙哑，普通话，低沉略有颗粒感，慈祥地回忆往事，舒缓从容", 4018),
    ("senior_f", "长者女声", "慈和 · 舒缓", SENIOR, "七十多岁老奶奶的声音，苍老带一点颤音，普通话，慈祥温和，笑眯眯地给孙辈讲故事，语速稍慢", 4157),
)


def main():
    import numpy as np
    import mlx.core as mx
    import soundfile as sf
    from scipy.signal import resample_poly
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--only", nargs="+")
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    model = vox.get_model()
    catalog = {}
    for key, label, detail, text, prompt, seed in VOICES:
        catalog[key] = dict(label=label, description=detail, text=text)
        if args.only and key not in args.only:
            continue
        dest = args.output / (key + ".wav")
        if dest.exists():
            raise FileExistsError(dest)
        mx.random.seed(seed + args.offset)
        output = next(model.generate(text=text, instruct=prompt, cfg_value=2.0, inference_timesteps=12, max_tokens=92))
        assert output.sample_rate == 48000
        a = resample_poly(np.asarray(output.audio, dtype=np.float32).flatten(), 1, 2)
        loud = np.flatnonzero(abs(a) > max(0.003, np.max(abs(a))*0.012))
        a = a[max(0, loud[0]-2880):loud[-1]+4800]
        a = a * min(0.89 / np.max(abs(a)), 0.105 / np.std(a))
        if not (np.isfinite(a).all() and 3 < len(a)/24000 < 14):
            raise ValueError(f"Invalid sample {key}")
        fade = np.linspace(0, 1, 144)
        a[:144] *= fade
        a[-144:] *= fade[::-1]
        sf.write(dest, a, 24000, subtype="PCM_16")
        print(label, key, "duration", round(len(a)/24000, 2), "rms", round(float(np.std(a)), 3), flush=True)
    if not args.only:
        (args.output / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
