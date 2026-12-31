"""Spoken style presets. Keep voice continuation and expression control exclusive."""
import re

DEFAULT_STYLE = "chat"
LEVELS = ("light", "natural", "strong")
# Only describe the performance. The reference supplies speaker characteristics.
STYLES = {
    "chat": ("自然聊天", (
        "放松地和朋友说话，口语化，语速舒缓，轻轻带过",
        "像跟朋友聊天，轻松亲切，语调有起伏，重音自然",
        "像碰到老朋友一样兴致勃勃，笑着分享，语调轻快，抑扬顿挫",
    )),
    "video": ("短视频口播", (
        "轻松自信地对着镜头分享，重点清楚，语速适中",
        "活泼、有感染力的短视频口播，节奏轻快，强调重点，停顿自然",
        "兴奋又惊喜，眉飞色舞地跟朋友分享好消息，语调轻快，抑扬顿挫",
    )),
    "warm": ("温暖叙述", (
        "轻声细语，温和而平静，语速稍慢，停顿舒缓",
        "语速稍慢，温暖放松，微笑着娓娓道来",
        "饱含真挚的感情，温暖动人地讲故事，轻重有变化，尾音柔和",
    )),
    "explain": ("专业讲解", (
        "平和耐心地解释，语速稍慢，吐字清晰，语气放松",
        "耐心地讲解，语气自信亲切，层次分明，关键处放慢、加重",
        "热情自信地讲解，节奏明快，语调抑扬顿挫，重点突出",
    )),
    "original": ("跟随原声", ()),
}


def instruction(style, level="natural", extra=""):
    if style not in STYLES or level not in LEVELS:
        raise ValueError("请重新选择语气和表现力。")
    if style == "original":
        return ""
    extra = re.sub(r"[()（）\r\n]+", "，", extra).strip(" ，,")
    preset = STYLES[style][1][LEVELS.index(level)]
    return preset + ("，" + extra if extra else "")


def segment_text(text, limit=64):
    """Keep adjacent sentences in context. Mark paragraph boundaries for pacing."""
    out = []
    for paragraph in re.split(r"\n[ \t]*\n+", text.strip()):
        # Turn spoken line breaks into punctuation only where a pause is missing.
        paragraph = re.sub(r"(?<![。？！!?…；;：:，,、.])\s*\n\s*", "，", paragraph.strip())
        paragraph = re.sub(r"\s*\n\s*", "", paragraph).strip()
        if not paragraph:
            continue
        first = True
        while paragraph:
            cut = len(paragraph)
            if cut > limit:
                # Prefer complete phrases and leave trailing punctuation with its word.
                for pattern in (r'[。！？!?…；;]+[”’」』"]*|\.(?=\s)', r'[，,、：:]\s*|\s+'):
                    options = [m.end() for m in re.finditer(pattern, paragraph)
                               if 6 <= m.end() <= limit and len(paragraph)-m.end() >= 5]
                    if options:
                        cut = options[-1]
                        break
                else:
                    cut = min(limit, len(paragraph)-5)
            part, paragraph = paragraph[:cut].strip(), paragraph[cut:].strip()
            if part:
                out.append((part, 0.34 if first and out else 0.14))
                first = False
            if not paragraph:
                break
    return out
