"""Local A/B measurements and production WAV finishing. No personal speech is logged."""
from boot import UserError
import math
import re
import unicodedata

import numpy as np
import soundfile as sf
import torch

from engine import seed_all
from speech import recognize
from tune import adjusted

# Small sampling and pacing adjustments. Prosody still comes from the recording.
READINGS = {
    "natural": (5, 1., 1., 1., 1.),
    "bright": (7, .96, 1.04, 1.04, .85),
    "warm": (6, .95, .96, .95, 1.24),
    "clear": (4, .92, .88, .98, 1.08),
}


def letters(value):
    value = unicodedata.normalize("NFKC", value).lower()
    return "".join(c for c in value if c.isalnum())


def errors(target, actual):
    """Character edit rate for choosing takes, not a measure of perceived quality."""
    def normalize_numbers(value):
        if not re.search(r"[\u3400-\u9fff]",value) or not re.search(r"\d",value):
            return value
        import cn2an
        try:
            return cn2an.transform(value, "an2cn")
        except (ValueError, IndexError, ArithmeticError):
            return value
    target, actual = (letters(normalize_numbers(v)) for v in (target,actual))
    prev = list(range(len(actual)+1))
    for i, a in enumerate(target, 1):
        row = [i]
        for j, b in enumerate(actual, 1):
            row.append(min(prev[j]+1, row[-1]+1, prev[j-1]+int(a != b)))
        prev = row
    return prev[-1] / max(1, len(target))


def finish(wav, rate):
    x = wav.copy()
    x -= x.mean()
    peak = float(abs(x).max())
    if not math.isfinite(peak) or peak < .001:
        raise UserError("输出声音异常，请换一段清晰的参考录音。")
    width = rate // 100
    frames = x[:len(x)//width*width].reshape(-1, width)
    levels = np.sqrt(np.mean(frames**2, axis=1))
    active = np.flatnonzero(levels > max(.0004, .023*float(levels.max())))
    if len(active) < 6:
        raise UserError("合成结果过短，请尝试更完整的一句话。")
    # Keep breath and consonant onsets, but remove long dead air on either end.
    x = x[max(0, active[0]-9)*width:(active[-1]+14)*width]
    rms = np.sqrt(np.mean(levels[active]**2))
    x = x * min(4., .92/peak, .10/max(rms, .001))
    fade = max(2, int(rate*.006))
    ramp = np.linspace(0,1,fade, dtype="float32")
    x[:fade] *= ramp
    x[-fade:] *= ramp[::-1]
    return x


def take(model, prompt, target, style, seed):
    k, top_p, temp, speed, _ = READINGS[style]
    # Lazy checkpoint construction consumes random numbers. Complete it
    # before seeding, so a cold preview and the saved take use the same sequence.
    _ = model.gpt
    seed_all(seed)
    sem = model.predict(prompt, target, k=k, top_p=top_p, temperature=temp)
    # Separate vocoder randomness from the length of the autoregressive loop.
    seed_all(seed ^ 0x340db19)
    return model.decode(prompt, target, sem, speed=speed)


def best_take(model, prompt, line, style, seed, review, identity, retry):
    """Choose intelligible takes first. Use speaker similarity only to resolve close reads."""
    target = model.encode_text(line)
    n_letters = len(letters(line))
    compare = review and identity is not None and n_letters >= 4
    if not review or n_letters < 3:
        attempts = 1
    else:
        attempts = 3 if compare else 2
    best = None
    best_rank = (math.inf, math.inf)
    best_err = math.inf
    chosen = 0
    for attempt in range(attempts):
        if attempt:
            retry(attempt)
        try:
            wav = take(model, prompt, target, style, (seed + attempt*7919) % 2**31)
            x = finish(wav, model.rate)
        except UserError:
            if attempt == attempts-1 and best is None:
                raise
            continue
        if attempts == 1:
            return x, 0., 0, 0
        err = errors(line, recognize(x, model.rate))
        # Repeated words and missed syllables take priority over a timbre gain.
        similarity = 0.
        if compare:
            similarity = float((identity*model.identity(x, model.rate)).sum())
            if not math.isfinite(similarity):
                similarity = -1.
        rank = (err, -similarity + .001*len(x)/model.rate)
        if rank < best_rank:
            best, best_rank, best_err, chosen = x, rank, err, attempt
        # With a personal reference compare at least two seeds. Only run the
        # third if no exact transcript matched, and avoid chasing digit formatting.
        if (not compare or attempt > 0) and (best_err == 0 or re.search(r"\d",line) and best_err <= .15):
            break
    if best is None:
        raise UserError("未生成有效音频，请换段更完整的录音。")
    return best, best_err, attempt, chosen


def render(model, prompt, parts, output, style, review, seed, changes, report, personal=True):
    results = []
    retries = 0
    selected = 0
    suspects = []
    reference = model.identity(prompt.wav16.numpy(), 16000) if review and personal else None
    with adjusted(model, changes):
        for idx, (line, gap) in enumerate(parts):
            if not letters(line):
                continue
            item = f"{idx+1} / {len(parts)}"
            report(f"正在合成 · {item}", idx, len(parts))

            def retry(attempt):
                label = "优选音色" if reference is not None and attempt==1 else "复核读音"
                report(f"{label} · {item}", idx, len(parts))

            best, err, count, which = best_take(
                model, prompt, line, style, seed+idx*1013, review, reference, retry)
            retries += int(count>0)
            selected += int(which>0)
            if err > 0:
                suspects.append(idx+1)
            if results:
                results.append(np.zeros(round(float(gap)*READINGS[style][4]*model.rate), dtype=np.float32))
            results.append(best)
    if not results:
        raise UserError("文稿中没有可朗读的字词。")
    final = np.concatenate([*results, np.zeros(round(model.rate*.13), dtype=np.float32)])
    sf.write(output, final, model.rate, subtype="PCM_16", format="WAV")
    return dict(seconds=round(len(final)/model.rate, 2), retries=retries, selected=selected, check=suspects,
                rate=model.rate, tuned=bool(changes))


def comparison(models, deltas, report):
    """Score unseen phrases with identical per-phrase seeds. Only metrics survive.
    Acoustic deltas and semantic deltas are evaluated separately. A head can lower
    teacher-forcing loss and still reduce real speaker similarity on new text.
    """
    result = {}
    for model, prompt in models:
        acoustic = "acoustic" if model.variant == "v2" else "flow"
        if not ({"head", acoustic} & deltas.keys()):
            continue
        candidates = [[]]
        if acoustic in deltas:
            candidates.append([acoustic])
        if "head" in deltas:
            candidates.append([*candidates[-1], "head"])
        voice = model.identity(prompt.wav16.numpy(), 16000)
        lines = ["窗外的雨停了，一起去走走吧。", "这个小细节，你注意到了吗？"]
        rows = []
        for i, line in enumerate(lines):
            text = model.encode_text(line)
            scores = []
            for j, keys in enumerate(candidates):
                count = i*len(candidates)+j+1
                total = len(candidates)*len(lines)
                report(f"对照新文稿 · {model.rate//1000} kHz · {count}/{total}", count, total)
                try:
                    with adjusted(model, {k: deltas[k] for k in keys}):
                        x = take(model, prompt, text, "natural", 533+i*322)
                    y = finish(x, model.rate)
                    sim = float((model.identity(y, model.rate)*voice).sum())
                    error = errors(line, recognize(y, model.rate))
                    if not math.isfinite(sim):
                        raise UserError("音色检查失败。")
                    scores.append((sim, error))
                except UserError:
                    scores.append((0., 1.))
            rows.append(scores)
        stats = np.asarray(rows, dtype=float)
        mean = stats.mean(0)
        valid = [j for j in range(1,len(candidates))
                 if mean[j,1] <= mean[0,1]+.005 and mean[j,1] <= .24
                 and mean[j,0] >= mean[0,0]-.015 and mean[j,0] >= .36
                 and min(stats[:,j,0]-stats[:,0,0]) >= -.04]
        if not valid:
            continue
        best = max(valid, key=lambda j: mean[j,0] - .5*mean[j,1])
        # A near-tie remains available for listening, with the original as default.
        use = (mean[best,0] >= mean[0,0]+.001 or
               mean[best,1] < mean[0,1] and mean[best,0] >= mean[0,0])
        result[model.variant] = dict(keys=candidates[best], use=bool(use),
            similarity=[round(float(mean[k,0]), 5) for k in (0,best)],
            error=[round(float(mean[k,1]), 5) for k in (0,best)], trials=len(lines))
    return result
