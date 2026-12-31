"""Audio input and offline transcription. No Torch dependency for ASR requests."""
import math
import re
from functools import lru_cache

import numpy as np
import soundfile as sf

from boot import ASR, UserError


def resample(x, rate, target=16000):
    if rate == target:
        return np.ascontiguousarray(x, dtype=np.float32)
    from scipy.signal import resample_poly
    gcd = math.gcd(rate, target)
    return resample_poly(x, target // gcd, rate // gcd).astype(np.float32)


def read_clip(path, minimum=2, maximum=15.1):
    try:
        with sf.SoundFile(path) as f:
            rate = f.samplerate
            if not (8000 <= rate <= 192000 and 1 <= f.channels <= 8):
                raise UserError("请使用常规的单声道或立体声录音。")
            if not minimum <= f.frames / rate <= maximum:
                raise UserError(f"参考录音需为 {minimum:g}–{int(maximum)} 秒。")
            x = f.read(dtype="float32", always_2d=True).mean(1)
    except (sf.LibsndfileError, OSError, ValueError):
        raise UserError("无法读取参考录音，请换一段清晰的人声。") from None
    x -= x.mean()
    peak = float(np.max(np.abs(x)))
    if not np.isfinite(peak) or peak < .005 or np.sqrt(np.mean(x*x)) < .0008:
        raise UserError("录音太轻或没有人声，请靠近麦克风重新录制。")
    x *= min(4., .92 / peak) if peak < .12 else min(1., .98 / peak)
    return x, rate


@lru_cache(maxsize=1)
def recognizer():
    import sherpa_onnx
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(ASR / "model.int8.onnx"), tokens=str(ASR / "tokens.txt"),
        num_threads=4, language="auto", use_itn=True, provider="cpu",
    )


def _decode(x, rate):
    recognizer_ = recognizer()
    s = recognizer_.create_stream()
    s.accept_waveform(16000, resample(x, rate))
    recognizer_.decode_stream(s)
    return s.result


def recognize(x, rate):
    return re.sub(r"<\|[^<>]*\|>", "", _decode(x, rate).text).strip()


def transcript(x, rate, text=""):
    text = text.strip() or recognize(x, rate)
    if not re.search(r"[\u3400-\u9fffA-Za-z0-9]", text):
        raise UserError("没有识别到清晰的原话，请填写录音中实际说的话。")
    if len(text) > 320:
        raise UserError("参考原话太长，请只填写这段录音里说的内容。")
    return text


def _pause_margins(quiet):
    """How many quiet frames are available on both sides of each cut?"""
    i = np.arange(len(quiet))
    left = np.maximum.accumulate(np.where(quiet, -1, i))
    right = np.minimum.accumulate(np.where(quiet, len(i), i)[::-1])[::-1]
    return np.r_[0, np.minimum(i[:-1]-left[:-1], right[1:]-i[1:]), 0]


def _sentence_marks(decoded, n, frames_per_second):
    """Use ASR token times to prefer pauses after words and complete sentences.
    Estimates are hints only, never a source of replacement text or a hard cut.
    """
    scores = np.zeros(n+1, dtype=np.float32)
    tokens, times = decoded.tokens, decoded.timestamps
    if not tokens or len(tokens) != len(times):
        return scores
    previous = None
    weight = 0.
    for token, when in zip(tokens, times):
        if not math.isfinite(when) or when < 0 or token.startswith("<|"):
            continue
        if any(c.isalnum() for c in token):
            if previous is not None and weight and when > previous:
                a = max(0, int((previous+.07)*frames_per_second))
                b = min(n, math.ceil((when+.03)*frames_per_second))
                scores[a:b] = np.maximum(scores[a:b], weight)
            previous, weight = when, 0.
        elif any(c in token for c in "。！？.!?…"):
            weight = 1.55
        elif any(c in token for c in "，,；;：:"):
            weight = max(weight, 0.34)
    return scores


def _split_points(frames, rms, threshold, background, capacity, marks):
    """Choose the number of phrases and their boundaries together on a 20 ms grid."""
    n = len(rms)
    shortest, longest = 155, 530
    # Penalize voiced boundaries and leave enough quiet on both sides for initial
    # and final consonants. Sustained digital silence is common in gated recordings.
    room = _pause_margins(rms < threshold)
    gated = _pause_margins(np.ptp(frames, axis=1) <= 1.e-4)
    smooth = np.convolve(rms, np.array([1,2,3,2,1])/9, mode="same")
    energy = np.r_[0., .5*(smooth[1:]+smooth[:-1]), 0.]
    penalty = 2.5*np.log1p(np.maximum(energy-background, 0.) / threshold)
    penalty += 2.4*np.maximum(0., 1.-room/8.)
    penalty -= 2.8*np.minimum(1., gated/7.)
    penalty -= marks*np.minimum(1., room/4.)
    penalty[-1] = 0.
    # Each row ends at a possible cut. Each column chooses a preceding
    # boundary. Charge a small cost per cut instead of fixing the clip count.
    duration = np.arange(longest, shortest-1, -1)
    # Decide the duration using the audio kept after trimming both edges.
    # Two pauses can add over half a second to a perfectly valid 10 s phrase.
    i = np.arange(n)
    first = np.minimum.accumulate(np.where(rms>threshold, i, n)[::-1])[::-1]
    last = np.maximum.accumulate(np.where(rms>threshold, i+1, 0))
    begins = np.r_[np.maximum(i, first-6), n]
    ends = np.r_[0, np.minimum(i+1, last+7)]
    windows = np.lib.stride_tricks.sliding_window_view
    starts = windows(np.pad(begins, (longest, 0)), len(duration))[:n+1]
    lengths = ends[:,None] - starts
    span_cost = (1.4 + ((lengths-334)/126.)**2).astype(np.float32)
    span_cost[(lengths>500) | (lengths<136)] = np.inf
    prev = np.full(n+1, np.inf, dtype=np.float32)
    prev[0] = 0
    best_cost = np.inf
    parents = []
    best_count = 0
    for count in range(1, min(capacity, n//shortest)+1):
        lo, hi = count*shortest, min(n, count*longest)
        history = windows(
            np.pad(prev, (longest,0), constant_values=np.inf), len(duration))
        costs = history[lo:hi+1] + span_cost[lo:hi+1]
        choice = costs.argmin(axis=1)
        parent = np.full(n+1, -1, dtype=int)
        parent[lo:hi+1] = np.arange(lo, hi+1) - duration[choice]
        parents.append(parent)
        prev.fill(np.inf)
        prev[lo:hi+1] = costs[np.arange(len(costs)),choice] + penalty[lo:hi+1]
        if count >= 2 and prev[n] < best_cost:
            best_count = count
            best_cost = prev[n]
    if not best_count:
        raise UserError("没有找到合适的分句位置，请换一段停顿清楚的录音。")
    points = [n]
    for parent in reversed(parents[:best_count]):
        points.append(int(parent[points[-1]]))
    points.reverse()
    return [(int(begins[a]),int(ends[b])) for a,b in zip(points,points[1:])]


def _training_clips(path, capacity):
    """Return training clips, with quiet edges and no writes to the original."""
    x, rate = read_clip(path, minimum=9.95, maximum=90.1)
    hop = rate // 50
    n = len(x)//hop
    frames = x[:n*hop].reshape(-1,hop)
    rms = np.sqrt(np.mean(frames**2,axis=1))
    level = max(.0001, float(np.percentile(rms,90)))
    background = min(level*.08, float(np.percentile(rms,10)))
    threshold = max(.0008, .038*level, 2.*background)
    if capacity < 2 or n > capacity*530:
        raise UserError("总片段数超过 16，请减少已勾选的补充录音。")
    full = _decode(x, rate)
    marks = _sentence_marks(full, n, rate/hop)
    clips = _split_points(frames, rms, threshold, background, capacity, marks)
    samples = []
    for a, b in clips:
        if np.count_nonzero(rms[a:b]>threshold) < 64:
            continue
        y = x[a*hop:b*hop].copy()
        if len(y) < rate*3:
            y = np.pad(y, (0, rate*3-len(y)))
        ramp = np.linspace(0.,1.,int(rate*.004),dtype=np.float32)
        y[:len(ramp)] *= ramp
        y[-len(ramp):] *= ramp[::-1]
        samples.append((y, rate))
    if len(samples)<2:
        raise UserError("补充录音中清晰人声太少，请使用约一分钟的单人独白。")
    return samples, full.text


def _context_candidate(short, whole):
    """Consider only a unique near match with the same two ends and character count."""
    n = len(short)
    if n < 10 or short in whole or n > len(whole):
        return None
    matches = set()
    for offset in range(len(whole)-n+1):
        if not whole.startswith(short[:2],offset) or not whole.startswith(short[-2:],offset+n-2):
            continue
        nearby = whole[offset:offset+n]
        changes = [(a,b) for a,b in zip(short,nearby) if a != b]
        if (0 < len(changes) <= min(2, n//10)
                and all('\u3400' <= c <= '\u9fff' for pair in changes for c in pair)):
            matches.add(nearby)
    return next(iter(matches)) if len(matches) == 1 else None


def _with_context(samples, index, candidate):
    """An adjacent two-clip decode must independently agree on the whole phrase."""
    left = max(0, index-1)
    joined = np.concatenate([samples[left][0],samples[left+1][0]])
    pair = recognize(joined, samples[left][1])
    positions = [i for i,c in enumerate(pair) if c.isalnum()]
    n = len(candidate)
    if len(positions) <= n:
        return None
    pos = positions[-n:] if index else positions[:n]
    if "".join(pair[i] for i in pos) != candidate:
        return None
    end = pos[-1]+1
    while end < len(pair) and pair[end] in '。！？!?，,.':
        end += 1
    phrase = pair[pos[0]:end]
    return phrase if len(phrase) <= 320 else None


def labeled_training(path, capacity, report):
    samples, full = _training_clips(path, capacity)
    whole = "".join(c for c in full if c.isalnum())
    labeled = []
    for i, (x, rate) in enumerate(samples):
        report(f"本机识别长录音 · {i+1} / {len(samples)}", i+1, len(samples))
        text = transcript(x, rate)
        if len(samples) >= 3:
            candidate = _context_candidate("".join(c for c in text if c.isalnum()),whole)
            if candidate:
                report(f"结合前后句复核 · {i+1} / {len(samples)}", i+1, len(samples))
                text = _with_context(samples,i,candidate) or text
        labeled.append((x,rate,text))
    return labeled
