"""Native offline GPT-SoVITS inference with the upstream v2ProPlus / V5 Turbo models."""
from boot import BERT, MODELS, UserError
from dataclasses import dataclass
from functools import cached_property, lru_cache
import os
import random
import re
import unicodedata
import warnings

import numpy as np
import torch
import torch.nn.functional as F
from speech import resample, transcript

warnings.filterwarnings("ignore", category=FutureWarning)
torch.set_num_threads(min(6, os.cpu_count() or 4))
torch.set_num_interop_threads(1)


def load(name):
    return torch.load(MODELS / name, map_location="cpu", weights_only=True)


def seed_all(value):
    random.seed(value)
    np.random.seed(value & 0xffffffff)
    torch.manual_seed(value)


@dataclass
class Text:
    ids: torch.Tensor
    bert: torch.Tensor


@dataclass
class Prompt:
    text: Text
    codes: torch.Tensor
    spec: torch.Tensor
    speaker: torch.Tensor | None
    wav16: torch.Tensor
    mel: torch.Tensor | None
    seconds: float


@lru_cache(maxsize=1)
def lexicon():
    import cmudict
    return cmudict.dict()


def english(word):
    from text.symbols2 import symbols
    dictionary = lexicon()
    # Common abbreviations in Mandarin are spoken letter by letter. CMUdict
    # also contains homographs, e.g. the single-syllable English word "ai".
    names = {"a":["EY1"],"i":["AY1"],"u":["Y","UW1"],"o":["OW1"]}
    spell = word.upper() in {
        "AI","API","GPT","TTS","VST","CPU","GPU","USB","TV","PC","UI","UX","PDF","PPT","ID",
        "LCD","LED","VR","AR","VIP","CEO","AIOT","IP","ASR","KPI","BGM","WAV"
    }
    word = word.lower()
    if not spell and word in dictionary:
        phonemes = dictionary[word][0]
    else:
        phonemes = [p for c in word if c in dictionary for p in names.get(c, dictionary[c][0])]
    return [p if p in symbols else "UNK" for p in phonemes]


class Engine:
    def __init__(self, variant="v2", device="cpu"):
        if variant not in {"v2", "v5"}:
            raise UserError("请选择 V2 Pro Plus 或 V5 Turbo。")
        self.variant = variant
        self.rate = 32000 if variant == "v2" else 48000
        self.device = device

    @cached_property
    def bert(self):
        from transformers import AutoModelForMaskedLM, AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(BERT, local_files_only=True)
        encoder = AutoModelForMaskedLM.from_pretrained(BERT, local_files_only=True)
        return tokenizer, encoder.eval().requires_grad_(False)

    @cached_property
    def hubert(self):
        from transformers import HubertModel
        return HubertModel.from_pretrained(MODELS / "chinese-hubert-base",
                                           local_files_only=True).eval().requires_grad_(False)

    @cached_property
    def sv(self):
        from ERes2NetV2 import ERes2NetV2
        encoder = ERes2NetV2(baseWidth=24, scale=4, expansion=4)
        encoder.load_state_dict(load("sv/pretrained_eres2netv2w24s4ep4.ckpt"))
        return encoder.eval().requires_grad_(False)

    @cached_property
    def gpt(self):
        from AR.models.t2s_model import Text2SemanticDecoder
        ckpt = load("s1v3.ckpt")
        model = Text2SemanticDecoder(ckpt["config"], top_k=3)
        model.load_state_dict({k.removeprefix("model."): v for k,v in ckpt["weight"].items()})
        return model.eval().requires_grad_(False)

    @cached_property
    def synth(self):
        from module.models import SynthesizerTrn, SynthesizerTrnV3
        is_v2 = self.variant == "v2"
        ckpt = load("v2Pro/s2Gv2ProPlus.pth" if is_v2 else "gsv-v5-pretrained/s2Gv5turbo.pth")
        config = ckpt["config"]
        data = config["data"]
        options = dict(config["model"], version="v2ProPlus" if is_v2 else "v5turbo",
                       semantic_frame_rate="25hz")
        cls = SynthesizerTrn if is_v2 else SynthesizerTrnV3
        model = cls(data["filter_length"] // 2 + 1, config["train"]["segment_size"] // data["hop_length"],
                    n_speakers=data["n_speakers"], **options)
        result = model.load_state_dict(ckpt["weight"], strict=False)
        missing = [k for k in result.missing_keys if not k.startswith("enc_q.")]
        if missing:
            raise RuntimeError("s2G missing " + str(missing[:4]))
        # MPS on the Apple GPU miscomputes the split, strided linear
        # projections used by the V5 static cache. Use the full projection.
        if not is_v2 and self.device == "mps":
            model.cfm.use_static_cache = False
        return model.eval().requires_grad_(False).to(self.device)

    @cached_property
    def vocoder(self):
        from module.models import Generator
        model = Generator(initial_channel=100, resblock="1", resblock_kernel_sizes=[3,7,11],
                          resblock_dilation_sizes=[[1,3,5]]*3, upsample_rates=[10,6,2,2,2],
                          upsample_initial_channel=512, upsample_kernel_sizes=[20,12,4,4,4],
                          gin_channels=0, is_bias=True)
        model.remove_weight_norm()
        model.load_state_dict(load("gsv-v5-pretrained/vocoder.pth"))
        return model.eval().requires_grad_(False).to(self.device)

    @torch.no_grad()
    def encode_text(self, value):
        from text.cleaner import clean_text
        from text import cleaned_text_to_sequence
        value = unicodedata.normalize("NFKC", value).replace("’", "'").strip()
        if re.search(r"[\u3040-\u30ff\uac00-\ud7af\u0400-\u04ff]", value):
            raise UserError("此模式支持中文和英文，其他语言可切到 Qwen3-TTS。")
        if not re.search(r"[.!?。！？…]$", value):
            value += "。"
        tokens, features = [], []
        blocks = re.split(r"([a-zA-Z]+(?:'[a-zA-Z]+)*)", value)
        for index, block in enumerate(blocks):
            block = block.strip()
            if not block:
                continue
            if block[0].isascii() and block[0].isalpha():
                phones = english(block)
                before = bool(index and re.search(r"[\u3400-\u9fff]\s*$", blocks[index-1]))
                after = bool(index+1 < len(blocks) and re.match(r"\s*[\u3400-\u9fff]", blocks[index+1]))
                # Short English fragments need a phonetic boundary in Mandarin.
                if len(phones) < 4 and (before or after):
                    if block.isupper():
                        phones = [",", *phones]
                    elif before and after:
                        phones = ["SP", *phones, "SP"]
                f = torch.zeros((len(phones), 1024))
            else:
                phones, align, norm = clean_text(block, "zh", "v2")
                if not phones:
                    continue
                tokenizer, model = self.bert
                ids = tokenizer(norm, return_tensors="pt")
                if ids["input_ids"].size(-1) != len(align) + 2:
                    raw = tokenizer.convert_tokens_to_ids(list(norm))
                    ids = {"input_ids": torch.tensor([[tokenizer.cls_token_id, *raw, tokenizer.sep_token_id]])}
                if len(align) > 500:
                    raise UserError("单句过长，请加标点分句。")
                encoded = model(**ids, output_hidden_states=True).hidden_states[-3][0, 1:-1]
                f = torch.repeat_interleave(encoded, torch.tensor(align), dim=0)
            tokens.extend(cleaned_text_to_sequence(phones, "v2"))
            features.append(f)
        if len(tokens) < 2:
            raise UserError("缺少可朗读的字词。")
        return Text(torch.tensor([tokens]), torch.cat(features).T.unsqueeze(0).contiguous())

    def fbanks(self, audio):
        import kaldi
        return kaldi.fbank(audio[None], num_mel_bins=80, sample_frequency=16000, dither=0)[None]

    @torch.no_grad()
    def identity(self, x, rate):
        wave16 = torch.from_numpy(resample(x, rate))
        return F.normalize(self.sv(self.fbanks(wave16)), dim=-1)

    @torch.no_grad()
    def prepare(self, x, rate, original=""):
        from module.mel_processing import spectrogram_torch, mel_spectrogram_torch
        if not 2.95 <= len(x) / rate <= 10.05:
            raise UserError("GPT-SoVITS 需要 3–10 秒的单人参考音频，建议 6–9 秒。")
        text = self.encode_text(transcript(x, rate, original))
        wave16 = torch.from_numpy(resample(x, rate))
        wave32 = torch.from_numpy(resample(x, rate, 32000))[None]
        states = self.hubert(F.pad(wave16[None], (0, 9600))).last_hidden_state.transpose(1,2)
        codes = self.synth.extract_latent(states.to(self.device))[:,0].cpu()
        spec = spectrogram_torch(wave32, 2048, 32000, 640, 2048, center=False)
        if self.variant == "v2":
            spk = self.sv.forward3(self.fbanks(wave16)).to(self.device)
            mel = None
        else:
            spk = None
            mel = mel_spectrogram_torch(wave32, n_fft=1280, win_size=1280, hop_size=320,
                                        num_mels=100, sampling_rate=32000, fmin=0, fmax=None, center=False)
            mel = ((mel + 12) / 7 - 1).to(self.device)
        return Prompt(text, codes, spec.to(self.device), spk, wave16, mel, len(x)/rate)

    @torch.no_grad()
    def predict(self, prompt, target, k=5, top_p=1., temperature=1., repetition=1.35):
        whole = torch.cat((prompt.text.ids, target.ids), 1)
        lengths = torch.tensor([whole.size(1)])
        bert = torch.cat((prompt.text.bert, target.bert), -1)
        limit = min(1150, max(110, target.ids.size(1)*9+55))
        semantic, count = self.gpt.infer_panel(
            whole, lengths, prompt.codes, bert, top_k=k, top_p=top_p,
            early_stop_num=limit, temperature=temperature, repetition_penalty=repetition)
        if count >= limit or count < 8:
            raise UserError("这句话的节奏不稳定，请换段清晰的参考音频，或加标点再试。")
        return semantic[:, -count:].unsqueeze(0).contiguous()

    @torch.no_grad()
    def decode(self, prompt, target, semantic, speed=1., noise=.5):
        net = self.synth
        ids = target.ids.to(self.device)
        semantic = semantic.to(self.device)
        if self.variant == "v2":
            wav = net.decode(semantic, ids, prompt.spec, noise_scale=noise,
                             speed=speed, sv_emb=prompt.speaker)[0,0]
        else:
            from module.models_v5 import synthesize_v5_mel
            ref, ge = net.decode_encp(prompt.codes[None].to(self.device), prompt.text.ids.to(self.device),
                                     prompt.spec)
            feat, _ = net.decode_encp(semantic, ids, prompt.spec, ge, speed)
            mel = synthesize_v5_mel(net, ref, feat, prompt.mel, 4, 0.)
            wav = self.vocoder((mel + 1)*7-12)[0,0]
        x = wav.cpu().float().numpy()
        if not np.isfinite(x).all() or len(x) < self.rate * .15 or np.max(np.abs(x)) < .001:
            raise UserError("生成的人声太轻，请检查录音和参考原话。")
        return x
