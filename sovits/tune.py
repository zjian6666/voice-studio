"""Per-speaker partial fine-tuning. Only the two small parameter deltas may leave RAM."""
from dataclasses import dataclass
from contextlib import contextmanager
import math
import random
import torch
from torch.nn import functional as F

from boot import UserError
from engine import Engine, Prompt, seed_all
from speech import resample


@dataclass
class Example:
    prompt: Prompt
    wav32: torch.Tensor


def example(model, x, rate, text=""):
    prompt = model.prepare(x, rate, text)
    return Example(prompt, torch.from_numpy(resample(x, rate, 32000))[None])


def partition(size):
    # Reserve contiguous unseen regions, without moving the padding into validation.
    end = max(8, round(size * .22))
    return size - end, end


@torch.no_grad()
def teacher_rows(net, item):
    p = item.prompt
    phones = p.text.ids
    # Discard all artificial trailing silence and don't train the end-of-speech token.
    codes = p.codes[:, :int(p.seconds * 25)].long()
    pos, mask, targets = net.make_input_data(phones, torch.tensor([phones.size(1)]),
                                              codes, torch.tensor([codes.size(1)]), p.text.bert)
    decoded, _ = net.h((pos, None), mask=mask)
    # Causal next-token training, following Text2SemanticDecoder.forward_old.
    return decoded[0, phones.size(1)-1:-1], targets[0, :-1]


def train_gpt(net, examples):
    rows = [teacher_rows(net, item) for item in examples]
    if len(rows) > 1:
        train, held = rows[:-1], rows[-1:]
    else:
        x, y = rows[0]
        cut, _ = partition(len(y))
        train, held = [(x[:cut], y[:cut])], [(x[cut:], y[cut:])]
    x, y = (torch.cat(values) for values in zip(*train))
    vx, vy = (torch.cat(values) for values in zip(*held))
    w = net.ar_predict_layer.weight.detach()
    delta = torch.zeros_like(w, requires_grad=True)
    optimizer = torch.optim.AdamW([delta], lr=4e-5, weight_decay=.01)
    base = F.linear(x, w).detach()
    target = F.softmax(base, -1)
    def evaluate(change):
        with torch.no_grad():
            return F.cross_entropy(F.linear(vx, w + change), vy).item()

    original = best = evaluate(delta)
    result = torch.zeros_like(w)
    keep = 0
    for step in range(1, 13 + min(len(rows)*2, 16)):
        optimizer.zero_grad(set_to_none=True)
        logits = base + F.linear(x, delta)
        # Retain the base distribution on the tiny personal dataset.
        loss = F.cross_entropy(logits, y) + 1.8*F.kl_div(F.log_softmax(logits, -1), target, reduction="batchmean")
        loss.backward()
        torch.nn.utils.clip_grad_norm_([delta], .25)
        optimizer.step()
        valid = evaluate(delta)
        if math.isfinite(valid) and valid < best - 1e-5:
            best, result, keep = valid, delta.detach().clone(), step
        if step - keep >= 5:
            break
    return result, dict(before=original, after=best, steps=keep, held=len(vy))


@torch.no_grad()
def acoustic_rows(net, item):
    p = item.prompt
    codes = p.codes[:, None, :int(p.seconds * 25)]
    # Freeze the speech encoder, VQ, prior and flow. Extract the exact inputs used
    # by the generator in the released model rather than reimplementing the forward pass.
    state = {}
    def capture(_, args, kwargs):
        state["z"] = args[0].detach()
        state["g"] = kwargs["g"].detach()
    handle = net.dec.register_forward_pre_hook(capture, with_kwargs=True)
    try:
        net.decode(codes, p.text.ids, p.spec, noise_scale=.35, sv_emb=p.speaker)
    finally:
        handle.remove()
    frames = min(state["z"].size(-1), item.wav32.size(-1)//640)
    return state["z"][..., :frames], state["g"], item.wav32[..., :frames*640]


def train_acoustic(net, examples, report):
    from module.mel_processing import mel_spectrogram_torch
    rows = [acoustic_rows(net, ex) for ex in examples]
    if len(rows) > 1:
        train = rows[:-1]
        val = rows[-1]
    else:
        z, g, y = rows[0]
        split, _ = partition(z.size(-1))
        train = [(z[..., :split], g, y[..., :split*640])]
        val = z[..., split:], g, y[..., split*640:]

    def window(row, offset, length):
        z, g, y = row
        return z[..., offset:offset+length], g, y[..., offset*640:(offset+length)*640]

    def mel(wav):
        wav = wav / (wav.square().mean().sqrt().detach().clamp_min(.008)*20.)
        return mel_spectrogram_torch(wav, n_fft=2048, num_mels=100, sampling_rate=32000,
                                     hop_size=640, win_size=2048, fmin=0, fmax=12000)[..., 3:-3]

    def score(row):
        z, g, y = row
        output = net.dec(z, g=g)[:, 0]
        a, b = mel(output), mel(y)
        return F.l1_loss(a, b) + .5*F.l1_loss(a.mean(-1), b.mean(-1))

    bias = net.dec.cond.bias
    base = bias.detach().clone()
    # Select an active held-out interval. Avoid tuning to a long pause at the end.
    w = min(60, val[0].size(-1))
    val = max([window(val, off, w) for off in range(0, val[0].size(-1)-w+1, 10)],
              key=lambda row: float(row[2].square().mean()))
    with torch.no_grad():
        original = best = score(val).item()
    result = torch.zeros_like(base)
    keep = 0
    bias.requires_grad_(True)
    rnd = random.Random(221)
    try:
        opt = torch.optim.Adam([bias], lr=.004)
        steps = max(12, len(train) * 3)
        for i in range(1, steps+1):
            if i == 1 or i % 3 == 0:
                report(f"正在微调声码器 · {i} / {steps}", i, steps)
            row = train[(i-1) % len(train)]
            size = min(44, row[0].size(-1))
            batch = window(row, rnd.randint(0, row[0].size(-1)-size), size)
            if batch[2].square().mean() < 1e-6:
                continue
            opt.zero_grad(set_to_none=True)
            loss = score(batch) + (bias - base).square().mean() * 5.
            loss.backward()
            torch.nn.utils.clip_grad_norm_([bias], .5)
            opt.step()
            if i % 2 == 0:
                with torch.no_grad():
                    valid = score(val).item()
                if math.isfinite(valid) and valid < best - 1e-5:
                    best, result, keep = valid, (bias - base).detach().clone(), i
                if i - keep >= 6:
                    break
    finally:
        with torch.no_grad():
            bias.copy_(base)
        bias.grad = None
        bias.requires_grad_(False)
    return result, dict(before=original, after=best, steps=keep, held=w)


@contextmanager
def adjusted(model, deltas):
    """Always restore the exact base tensors, including on a failed synthesis."""
    params = {}
    if "head" in deltas:
        params["head"] = model.gpt.ar_predict_layer.weight
    if "acoustic" in deltas and model.variant == "v2":
        params["acoustic"] = model.synth.dec.cond.bias
    if "flow" in deltas and model.variant == "v5":
        params["flow"] = model.synth.cfm.estimator.proj_out.weight
    originals = {}
    try:
        with torch.no_grad():
            for key, par in params.items():
                change = deltas[key]
                if (change.shape != par.shape or change.dtype != torch.float32
                        or not torch.isfinite(change).all() or change.abs().max() > (.25 if key=="acoustic" else .008)):
                    raise UserError("微调文件与本地模型不匹配，请重新微调或切回原版。")
                originals[key] = par.clone()
                par.add_(change.to(par.device))
        yield
    finally:
        with torch.no_grad():
            for key, old in originals.items():
                params[key].copy_(old)


def train(model, samples, report):
    if model.variant != "v2" or model.device != "cpu":
        raise ValueError("training runtime mismatch")
    seconds = sum(len(x)/rate for x,rate,_ in samples)
    if seconds < 5.95:
        raise UserError("微调建议至少准备 6 秒清晰人声，可多选同一人的录音。")
    seed_all(211)
    report("正在提取发音和音色特征", 1, 4)
    examples = [example(model, *sample) for sample in samples]
    report("正在微调 GPT 语义预测层", 2, 4)
    head, semantics = train_gpt(model.gpt, examples)
    report("正在准备声学对照", 3, 4)
    acoustic, spectra = train_acoustic(model.synth, examples, report)
    info = dict(seconds=round(seconds, 2), clips=len(examples), semantics=semantics, spectra=spectra)
    changes = {}
    if semantics["steps"]:
        changes["head"] = head
    if spectra["steps"]:
        changes["acoustic"] = acoustic
    return changes, info, examples[0].prompt


@torch.no_grad()
def flow_rows(model, examples, report):
    """Cache frozen DiT features at different flow times. CFMV5 target is x1-x0."""
    net = model.synth
    train, valid = [], []
    estimator = net.cfm.estimator
    hidden = []
    def capture(_, args):
        hidden.append(args[0].detach())
    handle = estimator.proj_out.register_forward_pre_hook(capture)
    try:
        for i, ex in enumerate(examples):
            report(f"正在学习 48 kHz 音色 · {i+1} / {len(examples)}", i, len(examples))
            p = ex.prompt
            codes = p.codes[:, None, :int(p.seconds * 25)]
            features, _ = net.decode_encp(codes, p.text.ids, p.spec)
            frames = min(features.shape[-1], p.mel.shape[-1])
            if len(examples) > 1:
                intervals = [(0, frames, valid if i == len(examples)-1 else train)]
            else:
                split, length = partition(frames)
                intervals = [(0, split, train), (split, length, valid)]
            for offset, count, rows in intervals:
                audio = p.mel[..., offset:offset+count]
                feats = features[..., offset:offset+count]
                times = (.12,.56,.82) if rows is valid else (.04,.27,.53,.76)
                for j, time in enumerate(times):
                    # This is the release's flow-matching input with a masked prompt.
                    prefix = int(count * (.18 if j % 2 else .35))
                    noise = torch.randn_like(audio)
                    sample = noise.lerp(audio, time)
                    prompt = torch.zeros_like(audio)
                    prompt[..., :prefix] = audio[..., :prefix]
                    sample[..., :prefix] = 0
                    estimator(sample, prompt, torch.tensor([count]), torch.tensor([time]),
                              text0=feats, use_grad_ckpt=False)
                    h = hidden.pop()[0, prefix:].clone()
                    target = (audio-noise)[0, :, prefix:].T.contiguous()
                    rows.append((h, target))
    finally:
        handle.remove()
    return train, valid


def train_flow(model, examples, report):
    training, validation = flow_rows(model, examples, report)
    layer = model.synth.cfm.estimator.proj_out
    # The base DiT and vocoder remain frozen. Bound the learned projection change.
    delta = torch.zeros_like(layer.weight, requires_grad=True)
    w, b = layer.weight.detach(), layer.bias.detach()
    def dataset(rows):
        x, target = [torch.cat(values) for values in zip(*rows)]
        return x, target - F.linear(x, w, b)
    x, y = dataset(training)
    vx, vy = dataset(validation)
    original = best = vy.square().mean().item()
    result = torch.zeros_like(delta)
    keep = 0
    optimizer = torch.optim.Adam([delta], lr=3e-5)
    for step in range(1, 25):
        optimizer.zero_grad(set_to_none=True)
        estimate = F.linear(x, delta)
        loss = F.mse_loss(estimate, y) + 1.25*estimate.square().mean()
        loss.backward()
        optimizer.step()
        with torch.no_grad():
            valid = F.mse_loss(F.linear(vx, delta), vy).item()
        if math.isfinite(valid) and valid < best - 1e-7:
            best, result, keep = valid, delta.detach().clone(), step
        if step-keep >= 5:
            break
    return result, dict(before=original, after=best, steps=keep, held=len(vy))


def train_all(samples, report):
    """Train on CPU, sharing the large encoders. Always discard unhelpful deltas."""
    if not 1 <= len(samples) <= 16:
        raise UserError("请选用 1–16 段同一人的参考录音。")
    seed_all(211)
    v2, v5 = Engine("v2"), Engine("v5")
    changes, info, primary = train(v2, samples, report)
    for key in ("bert", "hubert", "sv", "gpt"):
        if key in v2.__dict__:
            v5.__dict__[key] = v2.__dict__[key]
    extras = [example(v5, *sample) for sample in samples]
    flow, stats = train_flow(v5, extras, report)
    if stats["steps"]:
        changes["flow"] = flow
    info["flow"] = stats
    return changes, info, [(v5, extras[0].prompt), (v2, primary)]
