"""Loopback-only UI for the local edition of voice-clone-tts."""
import argparse
import base64
import binascii
import http.client
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
import wave
from urllib.parse import unquote, urlsplit

APP = Path(__file__).resolve().parent
ROOT = APP.parent
SCRATCH = ROOT / ".runtime"
sys.path.insert(0, str(ROOT / "voice-clone-tts" / "scripts"))
import voxcpm_say as vox
import gsv_local as gsv
from delivery import DEFAULT_STYLE, LEVELS, STYLES, segment_text
from local_models import MODELS, LANGUAGES, QWEN, SOVITS, VOX, options

ADDR = "127.0.0.1"
MANAGER_PORT = 0
TOKEN = secrets.token_hex(24)
LOCK = threading.Lock()
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voxcpm")
STATE = {"phase": "idle"}
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "application/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
PRODUCT = "voice-clone-tts-mlx-local-v1"
SAMPLES = APP / "presets"
PRESETS = json.loads((SAMPLES / "catalog.json").read_text(encoding="utf-8"))
for preset_id in PRESETS:
    if not re.fullmatch(r"[a-z]+_[mf]", preset_id):
        raise ValueError("内置声音编号无效。")
    STATIC[f"/presets/{preset_id}.wav"] = (f"presets/{preset_id}.wav", "audio/wav")
NAMES = "|".join(re.escape(item["label"]) for item in PRESETS.values())
OUTPUT_PATH = re.compile(r"/audio/(?:VoxCPM|Qwen3-TTS-Base|GPT-SoVITS)-(?:(?:" + NAMES +
                         r")-)?[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\.wav")


def voices():
    return {p.name: p for p in sorted(vox.VOICES.iterdir(), reverse=True)
            if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
            and (p / "ref.wav").is_file() and not (p / "ref.wav").is_symlink()}


def progress(message, done=0, total=1):
    with LOCK:
        STATE.update(message=message, done=done, total=total)


def reference(body, temp, packs):
    clip = Path(temp) / "ref.wav"
    name = body.get("voice", "")
    prompt = body.get("prompt","").strip()
    if name:
        folder = packs.get(name)
        if folder is None:
            raise ValueError("找不到这个音色，请重新选择录音。")
        vox.prepare_clip(folder / "ref.wav", clip)
        return clip, prompt or vox.pack_prompt(folder)
    try:
        data = base64.b64decode(body.pop("audio"), validate=True)
    except (ValueError, binascii.Error, KeyError):
        raise ValueError("请先录一段声音或导入音频。") from None
    source = Path(temp) / "source.audio"
    source.write_bytes(data)
    del data
    vox.prepare_clip(source, clip)
    return clip, prompt


def save_voice(clip, prompt, tag=None):
    tag = tag or datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    pack = "我的声音-" + tag
    with tempfile.TemporaryDirectory(dir=vox.VOICES, prefix=".new-") as stage:
        new = Path(stage) / "pack"
        new.mkdir(mode=0o700)
        shutil.copyfile(clip, new / "ref.wav")
        (new / "prompt.txt").write_text(prompt, encoding="utf-8")
        new.rename(vox.VOICES / pack)
    return pack


def voice_task(op, body):
    with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
        packs = voices()
        clip, prompt = reference(body, tmp, packs)
        if op == "voiceSample":
            return {"audio":base64.b64encode(clip.read_bytes()).decode("ascii")}
        if op == "transcribe":
            return {"text":gsv.transcribe(clip, progress)}
        if op == "saveVoice":
            return {"voice":save_voice(clip, prompt)}
        name = body["voice"]
        folder = packs[name]
        samples = [gsv.clip(clip, prompt)]
        seen = {gsv.file_hash(clip)}
        for i, key in enumerate(body.get("extra", [])):
            extra = packs.get(key)
            if extra is None:
                raise ValueError("补充录音已移动，请重新选择。")
            source = Path(tmp) / f"ref-{i}.wav"
            vox.prepare_clip(extra / "ref.wav", source)
            digest = gsv.file_hash(source)
            if digest in seen:
                raise ValueError("补充录音中存在相同片段，请只保留一份。")
            seen.add(digest)
            samples.append(gsv.clip(source, vox.pack_prompt(extra)))
        training = None
        if body.get("recording"):
            progress("正在整理补充录音")
            source = Path(tmp) / "supplement.audio"
            try:
                source.write_bytes(base64.b64decode(body.pop("recording"), validate=True))
            except (binascii.Error, ValueError):
                raise ValueError("补充录音格式无效，请重新导入。") from None
            training = Path(tmp) / "supplement.wav"
            vox.prepare_clip(source, training, training=True)
        profile = gsv.fit(folder, samples, progress, tmp, training)
        return {"voice":name,"profile":profile}


def train_voice(body):
    try:
        result = voice_task("train", body)
        with LOCK:
            STATE.update(phase="tuned", **result)
    except Exception as e:
        message = str(e) if isinstance(e, ValueError) else "微调未完成，请检查录音和音色文件夹。"
        with LOCK:
            STATE.update(phase="error", message=message[:240])


def submit_voice(op, body):
    if op not in ("transcribe","saveVoice","train","voiceSample") or not isinstance(body, dict):
        raise ValueError("无效的音色操作。")
    for k, limit in (("prompt",300), ("voice",200), ("audio",42*1024**2)):
        value = body.setdefault(k, "")
        if not isinstance(value, str) or len(value)>limit:
            raise ValueError("录音或原话长度有误。")
    if body.get("preset") or bool(body["voice"]) == bool(body["audio"]):
        raise ValueError("请选择一段自己的录音。")
    recording = body.get("recording","")
    if not isinstance(recording,str) or len(recording)>40*1024**2 or (recording and op!="train"):
        raise ValueError("请为微调选择一段不超过 30 MB 的长录音。")
    if op == "voiceSample" and not body["voice"]:
        raise ValueError("请选择一个已保存的音色。")
    if op == "train":
        extra = body.get("extra", [])
        if (not body["voice"] or not isinstance(extra,list) or len(extra)>15
            or any(not isinstance(s,str) or len(s)>200 for s in extra)
            or body["voice"] in extra or len(set(extra)) != len(extra)):
            raise ValueError("请选择已保存的个人音色，最多补充 15 段不同的录音。")
    if op == "saveVoice" and not body["audio"]:
        raise ValueError("请录制或导入一段新声音。")
    with LOCK:
        if STATE["phase"] == "busy":
            raise BusyError("正在处理上一项任务，请稍候。")
        previous = STATE.copy()
        STATE.clear()
        STATE.update(phase="busy", task=op, message="正在准备参考录音", done=0, total=1)
    if op == "train":
        POOL.submit(train_voice,body)
        return {"ok":True}
    try:
        return POOL.submit(voice_task,op,body).result()
    finally:
        with LOCK:
            STATE.clear()
            STATE.update(previous)


def generate(request, preview=False):
    try:
        preset = request.get("preset", "")
        speaker = PRESETS.get(preset)
        progress("正在准备播音音色" if speaker else "正在检查录音")
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            pack = request.get("voice")
            folder = None
            if speaker:
                clip = Path(temp) / "ref.wav"
                shutil.copyfile(SAMPLES / (preset + ".wav"), clip)
                prompt = speaker["text"]
            else:
                packs = voices()
                clip, prompt = reference(request, temp, packs)
                folder = packs.get(pack)
            style, level = request["style"], request["level"]
            engine = request["model"]
            qprompt = "" if request.get("speakerOnly") else prompt
            qmode = ("跟随预设" if speaker else "录音 + 原话") if qprompt else "仅参考音色"
            tone_label = "跟随预设" if speaker and style == "original" else STYLES[style][0]
            variant = request["variant"]
            reading = request["reading"]
            seed = request.get("seed")
            text = request["text"]
            extra = {}

            def label(name):
                if name == QWEN:
                    return qmode
                if name == SOVITS:
                    return gsv.VERSIONS[variant] + (" · 个人微调" if extra.get("tuned") else "")
                return tone_label

            def synthesize(name, tone=style, tuned=request.get("tuned")):
                if name == SOVITS:
                    wav, details = gsv.render(text, clip, prompt, progress, variant=variant, reading=reading,
                                              seed=seed, review=request["review"], pack=folder,
                                              tuned=tuned, personal=not speaker)
                    extra.update(details)
                    return wav
                if name == QWEN:
                    return vox.render(text, clip, qprompt, progress=progress, engine=QWEN,
                                      language=request["language"], seed=seed)
                return vox.render(text, clip, prompt, request["control"], progress,
                                  style=tone, level=level, seed=seed, engine=VOX)

            if preview:
                seed = secrets.randbits(31)
                kind = request["comparison"]
                pair = [VOX, QWEN]
                if engine == SOVITS:
                    pair = [request["against"], SOVITS]
                text = segment_text(text, limit=52 if SOVITS in pair else 64)[0][0]
                if kind == "models":
                    dry, wav = (synthesize(n) for n in pair)
                    first, second = (f'{MODELS[n]["label"]} · {label(n)}' for n in pair)
                elif kind == "tuning":
                    dry, wav = synthesize(SOVITS, tuned=False), synthesize(SOVITS, tuned=True)
                    first, second = "原版", "个人微调"
                else:
                    dry, wav = synthesize(VOX, "original"), synthesize(VOX)
                    first = "跟随预设" if speaker else STYLES["original"][0]
                    second = tone_label
                return dict(seed=seed, text=text, label=second, firstLabel=first, pair=pair,
                            comparison=kind, original=base64.b64encode(dry).decode("ascii"),
                            styled=base64.b64encode(wav).decode("ascii"))
            wav = synthesize(engine)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            tag = stamp + "-" + uuid.uuid4().hex[:6]
            prefix = MODELS[engine]["prefix"] + ("-" + speaker["label"] if speaker else "")
            path = vox.OUT / f'{prefix}-{tag}.wav'
            with path.open("xb") as f:
                f.write(wav)
            if not speaker and not pack and request.get("remember") is True:
                pack = save_voice(clip, prompt, tag)
            with wave.open(str(path), "rb") as f:
                seconds = round(f.getnframes() / f.getframerate(), 1)
                rate = f.getframerate()
        with LOCK:
            STATE.update(phase="done", file=path.name, duration=seconds, voice=pack or "",
                         preset=preset, model=engine, rate=rate, label=label(engine),
                         check=extra.get("check", []), retries=extra.get("retries", 0))
    except Exception as e:
        if not isinstance(e, ValueError):
            traceback.print_exc()
        msg = str(e) if isinstance(e, (ValueError, RuntimeError)) else "合成失败，请检查录音和文稿，或重新启动工作台。"
        if preview:
            raise ValueError(msg[:350]) from e
        with LOCK:
            STATE.update(phase="error", message=msg[:350])


def pack_duration(folder):
    try:
        with wave.open(str(folder / "ref.wav"), "rb") as audio:
            return round(audio.getnframes() / audio.getframerate(),2)
    except (OSError, EOFError, ValueError, wave.Error, ZeroDivisionError):
        return 0.


def app_info():
    packs = voices()
    return dict(app=PRODUCT, token=TOKEN, voices=list(packs),
                seconds={k:pack_duration(v) for k,v in packs.items()},
                paired=[k for k, v in packs.items() if vox.pack_prompt(v)],
                presets={k: dict(label=v["label"], description=v["description"])
                         for k, v in PRESETS.items() if (SAMPLES / (k + ".wav")).is_file()},
                styles=STYLES, defaultStyle=DEFAULT_STYLE, version=5,
                tuning={k: info for k,v in packs.items() if (info:=gsv.lookup(v))},
                models=options(), defaultModel=VOX, languages=LANGUAGES, managerPort=MANAGER_PORT)


class BusyError(ValueError):
    pass


def submit(body, preview=False):
    """Validate requests from the local web UI and the desktop worker identically."""
    if not isinstance(body, dict):
        raise ValueError("录音数据无效。")
    for key, limit in (("prompt", 300), ("text", 3000), ("voice", 200), ("control", 100), ("audio", 42*1024**2)):
        body.setdefault(key, "")
        if not isinstance(body[key], str) or len(body[key]) > limit:
            raise ValueError("请检查文字长度和录音格式。")
    preset = body.setdefault("preset", "")
    if not isinstance(preset, str) or (preset and preset not in PRESETS):
        raise ValueError("请选择有效的内置播音音色。")
    if preset:
        if body["voice"] or body["audio"] or body["prompt"] or body.get("remember"):
            raise ValueError("内置播音与个人录音不能同时使用。")
        sample = SAMPLES / (preset + ".wav")
        if sample.is_symlink() or not sample.is_file():
            raise ValueError("此音色文件缺失，请选择其他音色。")
    if not body["text"].strip() or not (preset or body["voice"] or body["audio"]):
        raise ValueError("请先选择声音并填写新文稿。")
    model = body.setdefault("model", VOX)
    if not isinstance(model, str) or model not in MODELS:
        raise ValueError("请选择已安装的合成模型。")
    language = body.setdefault("language", "auto")
    if not isinstance(language, str) or language not in LANGUAGES:
        raise ValueError("请选择支持的朗读语言。")
    if type(body.get("speakerOnly", False)) is not bool:
        raise ValueError("请选择有效的克隆方式。")
    if body["voice"] and body["audio"]:
        raise ValueError("请选择一段参考录音。")
    variant, reading = body.setdefault("variant","v5"), body.setdefault("reading","natural")
    if (not isinstance(variant,str) or variant not in gsv.VERSIONS
        or not isinstance(reading,str) or reading not in gsv.READINGS
        or type(body.setdefault("review", True)) is not bool
        or body.setdefault("against", VOX) not in (VOX,QWEN)
        or ("tuned" in body and type(body["tuned"]) is not bool)):
        raise ValueError("请选择有效的版本和节奏。")
    kind = body.setdefault("comparison", "style" if model == VOX else "models")
    if kind not in ("style", "models", "tuning") or (preview and model != VOX and kind == "style"):
        raise ValueError("请选择有效的试听方式。")
    if kind == "tuning" and (model != SOVITS or not body["voice"]):
        raise ValueError("请先选择已微调的个人音色。")
    style = body.setdefault("style", DEFAULT_STYLE)
    level = body.setdefault("level", "natural")
    if not isinstance(style, str) or style not in STYLES or level not in LEVELS:
        raise ValueError("请选择有效的语气和表现力。")
    if preview and kind == "style" and style == "original":
        raise ValueError("请先选择需要对比的语气。")
    seed = body.get("seed")
    if seed is not None and (type(seed) is not int or not 0 <= seed < 2**31):
        raise ValueError("试听已失效，请重新试听。")
    with LOCK:
        if STATE["phase"] == "busy":
            raise BusyError("正在处理上一条文稿，请稍候。")
        previous = STATE.copy()
        STATE.clear()
        STATE.update(phase="busy", message="正在对比试听" if preview else "准备合成", done=0, total=1)
    if preview:
        # Only return preview audio to the caller. Never add it to output or voice folders.
        try:
            comparison = POOL.submit(generate, body, True).result()
        finally:
            with LOCK:
                STATE.clear()
                STATE.update(previous)
        return comparison
    POOL.submit(generate, body)
    return {"ok": True}


def open_local(item):
    if os.name == "nt":
        os.startfile(str(item))
    else:
        subprocess.Popen(["/usr/bin/open", str(item)])


def wait_for_launcher():
    """Return when the desktop manager closes its private pipe."""
    if os.name != "nt":
        sys.stdin.buffer.readline()
        return

    # Avoid a blocking CRT read on fd 0 while native libraries are being
    # initialized. The launcher signals EOF and never sends application data.
    import ctypes
    from ctypes import wintypes
    import msvcrt
    import time
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                     wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD)
    peek.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    while peek(handle, None, 0, None, None, None):
        time.sleep(0.4)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self, write=False):
        host = f"{ADDR}:{self.server.server_port}"
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != host:
            return False
        if not write and self.path == "/":
            return True
        if origin and origin != "http://" + host:
            return False
        if self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"):
            return False
        return not write or secrets.compare_digest(self.headers.get("X-Vox-Token", ""), TOKEN)

    def reply(self, data, ct="application/json; charset=utf-8", code=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; media-src 'self' blob:; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if not self.allowed():
            return self.reply({}, code=403)
        path = unquote(urlsplit(self.path).path)
        if path in STATIC:
            name, mime = STATIC[path]
            return self.reply((APP / name).read_bytes(), mime)
        if path == "/api/info":
            return self.reply(app_info())
        if path == "/api/status":
            with LOCK:
                state = STATE.copy()
            return self.reply(state)
        if OUTPUT_PATH.fullmatch(path):
            audio = vox.OUT / path.split("/")[-1]
            if audio.is_file() and not audio.is_symlink():
                return self.reply(audio.read_bytes(), "audio/wav")
        return self.reply({}, code=404)

    def do_POST(self):
        if not self.allowed(write=True):
            return self.reply({}, code=403)
        if self.path in ("/api/outputs", "/api/voices"):
            folder = vox.OUT if self.path == "/api/outputs" else vox.VOICES
            open_local(folder)
            return self.reply({"ok": True})
        if self.path not in ("/api/generate", "/api/preview", "/api/transcribe", "/api/saveVoice", "/api/train", "/api/voiceSample"):
            return self.reply({}, code=404)
        preview = self.path == "/api/preview"
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 42 * 1024**2:
                raise ValueError("请使用小于 30 MB 的短录音。")
            body = json.loads(self.rfile.read(size))
            if self.path in ("/api/transcribe", "/api/saveVoice", "/api/train", "/api/voiceSample"):
                return self.reply(submit_voice(self.path.split("/")[-1],body))
            return self.reply(submit(body, preview), code=200 if preview else 202)
        except BusyError as e:
            return self.reply({"message": str(e)}, code=409)
        except ValueError as e:
            return self.reply({"message":str(e)}, code=400)


def main():
    global MANAGER_PORT
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--manager-port", type=int, help="Private parent launcher port")
    parser.add_argument("--port", type=int, default=8808)
    parser.add_argument("--test-stacks", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.test_stacks:
        # Only the disposable Windows integration test opts into this. Stack
        # locations go to the test stream, without user text or local variables.
        import faulthandler
        faulthandler.dump_traceback_later(75, repeat=True)
    if args.manager_port is not None:
        if args.port != 0 or not 1 <= args.manager_port <= 65535:
            parser.error("Use --port 0 and a valid manager port.")
        MANAGER_PORT = args.manager_port
    for d in (vox.VOICES, vox.OUT, SCRATCH):
        d.mkdir(exist_ok=True, parents=True, mode=0o700)
    url = f"http://{ADDR}:{args.port}/"
    try:
        server = ThreadingHTTPServer((ADDR, args.port), Handler)
    except OSError:
        if not args.port:
            raise
        try:
            connection = http.client.HTTPConnection(ADDR, args.port, timeout=2)
            connection.request("GET", "/api/info")
            if json.load(connection.getresponse()).get("app") != PRODUCT:
                raise ValueError()
        except Exception:
            sys.exit(f"端口 {args.port} 被其他程序占用，无法打开。")
        print("工作台已经启动", url)
        if args.open:
            open_local(url)
        return
    with server:
        url = f"http://{ADDR}:{server.server_port}/"
        if MANAGER_PORT:
            def watch_parent():
                # A closed pipe includes an unexpected exit of the desktop manager.
                wait_for_launcher()
                server.shutdown()

            threading.Thread(target=watch_parent, daemon=True).start()
            print(f"STUDIO_PORT={server.server_port}", flush=True)
        print(f"声音工作台  ·  VoxCPM 2 / Qwen3-TTS Base / GPT-SoVITS    {url}\n使用时请保留此窗口。按 Control + C 停止服务。", flush=True)
        if args.open:
            open_local(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("正在退出…")
        finally:
            POOL.shutdown(wait=True)


if __name__ == "__main__":
    main()
