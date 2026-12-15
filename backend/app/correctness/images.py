"""图片检测：疑似 AI 生成、重复使用（包括镜像、旋转后再用）。

- 元数据：读 PNG 文本块、EXIF 和 XMP，找生成工具留下的痕迹（Stable Diffusion 的 parameters、ComfyUI 的 workflow、
  IPTC 的 trainedAlgorithmicMedia 等）。有痕迹说明很可能是 AI 生成；没有痕迹说明不了什么（元数据很容易被抹掉）。
- 重复：每两张图比较差值哈希（dHash），连同镜像和旋转后的版本。思路参考 SciForensics、Image-Duplicate-Detector 等开源项目。
- 模型（可选）：设置 AI_IMAGE_MODEL 为 Hugging Face 上的图片分类模型并安装 transformers 后才运行，结果只作参考。

原图只在内存里处理，不落盘；报告里只保存缩略图。
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
import threading
from collections import Counter
from typing import Optional

from PIL import Image, ImageOps, ImageStat

from ..config import settings
from ..i18n import L
from .common import make_issue

log = logging.getLogger(__name__)
MIN_SIDE = 120          # 太小的图（图标、公式）不检查
MAX_IMAGES = 24
HAMMING_MAX = 6         # 64 位哈希最多差几位算“几乎相同”
MIN_STDDEV = 10         # 几乎纯色的图容易误判为重复，不参与比较
MODEL_THRESHOLD = 0.8

_GENERATORS = re.compile(r"midjourney|nijijourney|dall[\s·\-]?e|stable[\s\-]?diffusion|sdxl|comfyui|automatic1111|"
                         r"novelai|invokeai|firefly|imagen|flux\.1|leonardo\.ai|gpt-4o|sora", re.I)
_AI_KEYS = {"parameters", "prompt", "workflow", "sd-metadata", "invokeai_metadata", "dream", "negative_prompt"}
_IPTC_AI = (b"algorithmicmedia", b"compositesynthetic")   # IPTC digitalSourceType 里表示 AI 生成的取值
_TRANSFORMS = {
    "same": L("", ""),
    "mirror": L("左右镜像", "mirrored"),
    "flip": L("上下翻转", "flipped vertically"),
    "rot90": L("旋转 90°", "rotated 90°"),
    "rot180": L("旋转 180°", "rotated 180°"),
    "rot270": L("旋转 270°", "rotated 270°"),
}


def extract_pdf_images(data: bytes, limit: int = MAX_IMAGES * 2) -> list[dict]:
    """从 PDF 里取出嵌入的图片：[{"name", "data", "source"}]。"""
    from pypdf import PdfReader

    out: list[dict] = []
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        log.info("PDF 图片读取失败：%s", exc)
        return out
    for no, page in enumerate(reader.pages, 1):
        try:
            count = len(page.images)
        except Exception:
            continue
        for k in range(count):
            try:
                img = page.images[k]
                out.append({"name": f"p{no}-{k + 1}", "data": img.data, "source": L(f"PDF 第 {no} 页", f"PDF page {no}")})
            except Exception:
                continue
            if len(out) >= limit:
                return out
    return out


def dhash(im: Image.Image) -> int:
    gray = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = list(gray.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | int(px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def _variants(im: Image.Image) -> dict[str, int]:
    return {
        "same": dhash(im),
        "mirror": dhash(ImageOps.mirror(im)),
        "flip": dhash(ImageOps.flip(im)),
        "rot90": dhash(im.rotate(90, expand=True)),
        "rot180": dhash(im.rotate(180)),
        "rot270": dhash(im.rotate(270, expand=True)),
    }


def _distance(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def thumbnail(im: Image.Image, size: int = 360) -> str:
    small = ImageOps.contain(im.convert("RGB"), (size, size))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def metadata_signals(im: Image.Image, data: bytes) -> list[dict]:
    """元数据里 AI 生成工具留下的痕迹，每条是一段 {zh, en} 说明。"""
    signals, texts = [], []
    for key, value in (im.info or {}).items():
        if isinstance(value, bytes):
            value = value.decode("utf-8", "ignore")
        if not isinstance(value, str):
            continue
        if str(key).lower() in _AI_KEYS and len(value) > 10:
            signals.append(L(f"图片里存有生成参数（{key} 字段）", f"It stores generation parameters (the {key} field)"))
        texts.append(value)
    try:
        exif = im.getexif()
        texts += [v for tag in (270, 305, 315) if isinstance(v := exif.get(tag), str)]  # 描述、软件、作者
    except Exception:
        pass
    m = _GENERATORS.search(" ".join(texts)[:50000])
    if m:
        signals.append(L(f"元数据里出现生成工具名称“{m.group(0)}”", f'The metadata names a generator: "{m.group(0)}"'))
    lowered = data.lower()
    if any(token in lowered for token in _IPTC_AI):
        signals.append(L("元数据把它标注为 AI 生成内容（IPTC digitalSourceType）",
                         "The metadata labels it as AI-generated content (IPTC digitalSourceType)"))
    return signals


_model = None
_model_failed = False
_model_lock = threading.Lock()
_FAKE_LABEL = re.compile(r"\b(artificial|fake|ai|generated|synthetic)\b", re.I)


def _classifier():
    global _model, _model_failed
    if not settings.ai_image_model or _model_failed:
        return None
    with _model_lock:
        if _model is None:
            try:
                from transformers import pipeline

                _model = pipeline("image-classification", model=settings.ai_image_model)
            except Exception as exc:
                log.warning("AI 图片检测模型加载失败：%s", exc)
                _model_failed = True
                return None
    return _model


def model_score(im: Image.Image) -> Optional[float]:
    """模型认为是 AI 生成的概率；没配置模型时返回 None。"""
    clf = _classifier()
    if clf is None:
        return None
    try:
        preds = clf(im.convert("RGB"))
    except Exception as exc:
        log.info("AI 图片检测失败：%s", exc)
        return None
    return max((float(p["score"]) for p in preds if _FAKE_LABEL.search(str(p.get("label", "")))), default=0.0)


def _open(items: list[dict]) -> list[dict]:
    opened = []
    for item in items:
        try:
            im = Image.open(io.BytesIO(item["data"]))
            im.load()
        except Exception:
            continue
        if min(im.size) < MIN_SIDE:
            continue
        opened.append({**item, "im": im, "sha": hashlib.sha256(item["data"]).hexdigest()})
    # 同一张图出现 3 次以上（期刊 logo、页眉装饰）不算
    counts = Counter(r["sha"] for r in opened)
    return [r for r in opened if counts[r["sha"]] < 3][:MAX_IMAGES]


def screen_images(items: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """返回 (问题列表, 图片记录, 检查信息)。图片记录里有缩略图，供报告展示。"""
    opened = _open(items)
    records, issues, hashes = [], [], []
    for n, item in enumerate(opened, 1):
        im = item["im"]
        image_id = f"img{n}"
        signals = metadata_signals(im, item["data"])
        score = model_score(im)
        records.append({"id": image_id, "name": item["name"], "source": item["source"], "width": im.width,
                        "height": im.height, "thumb": thumbnail(im), "signals": signals,
                        "ai_score": None if score is None else round(score, 3)})
        if signals:
            issues.append(make_issue(
                "images", "high", L("图片疑似 AI 生成", "Image may be AI-generated"),
                L(f"{item['name']} 的元数据里有 AI 生成工具留下的痕迹：" + "；".join(s["zh"] for s in signals)
                  + "。实验图片应来自真实实验，请确认这张图的来源。",
                  f"The metadata of {item['name']} carries traces of an AI generator: " + "; ".join(s["en"] for s in signals)
                  + ". Experimental figures should come from real experiments; please confirm where this image came from."),
                evidence={"signals": signals}, image_ids=[image_id]))
        elif score is not None and score >= MODEL_THRESHOLD:
            issues.append(make_issue(
                "images", "medium", L("图片疑似 AI 生成", "Image may be AI-generated"),
                L(f"检测模型认为 {item['name']} 是 AI 生成的可能性约 {score:.0%}。模型会误判，只能作为线索。",
                  f"The detector estimates a {score:.0%} chance that {item['name']} is AI-generated. Detectors make mistakes; treat this as a lead only."),
                evidence={"ai_score": round(score, 3)}, image_ids=[image_id]))
        if ImageStat.Stat(im.convert("L")).stddev[0] >= MIN_STDDEV:
            hashes.append((image_id, item, _variants(im)))

    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            id_a, a, ha = hashes[i]
            id_b, b, hb = hashes[j]
            transform, dist = min(((k, _distance(ha["same"], v)) for k, v in hb.items()), key=lambda x: x[1])
            if dist > HAMMING_MAX:
                continue
            how = _TRANSFORMS[transform]
            src_a, src_b = a["source"], b["source"]
            zh_a = src_a["zh"] if isinstance(src_a, dict) else src_a
            zh_b = src_b["zh"] if isinstance(src_b, dict) else src_b
            en_a = src_a["en"] if isinstance(src_a, dict) else src_a
            en_b = src_b["en"] if isinstance(src_b, dict) else src_b
            issues.append(make_issue(
                "images", "medium", L("两张图片几乎相同", "Two images are nearly identical"),
                L(f"{a['name']}（{zh_a}）和 {b['name']}（{zh_b}）" + (f"在{how['zh']}后" if how["zh"] else "")
                  + "几乎相同，可能是同一张图重复使用。如果是有意复用（例如同一对照组），请在图注中说明。",
                  f"{a['name']} ({en_a}) and {b['name']} ({en_b}) are nearly identical"
                  + (f" once one is {how['en']}" if how["en"] else "")
                  + ". The same image may have been reused; if this is intentional (e.g. a shared control), say so in the caption."),
                evidence={"transform": transform, "distance": dist}, image_ids=[id_a, id_b]))
    return issues, records, {"count": len(records), "model": settings.ai_image_model or None}
