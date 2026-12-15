"""一致性、事实与逻辑检查（大模型）。

只采信能在原文里逐字找到的引文，找不到的一律丢弃，防止模型编造问题；置信度低于 0.6 的也不报告。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

import httpx

from ..config import settings
from ..i18n import L, L_safe
from ..llm import chat_json
from .common import make_issue

log = logging.getLogger(__name__)
MIN_CONFIDENCE = 0.6
MAX_ISSUES = 10

SYSTEM = """你是严谨的学术审稿助手，负责找出文章里“写错了”的地方。只报告以下四类问题：
1. inconsistency：同一个量（样本量、数值、年份、名称、方法设置等）在文中不同位置写得不一致；
2. calculation：明显的计算错误（加减、倍数、差值、百分比、单位换算）；
3. factual：有把握的事实错误（例如提出者、年份、定义写错）。没有把握就不要报告；
4. logic：前后矛盾，或结论和文中给出的数据明显不符。
不要报告：文风、语法、排版、引用格式、观点分歧、缺少引用、统计检验的 p 值（另有程序检查）。
quote 必须是从原文中逐字复制的最短片段（不超过 60 字），不能改写；inconsistency 要在 quote2 中给出另一处的原文片段。
每条给出中文解释 explanation 和英文解释 explanation_en，severity 取 high / medium / low，confidence 取 0 到 1。
最多报告 10 条，没有问题就返回空列表。只输出 JSON：
{"issues": [{"type": "inconsistency", "quote": "...", "quote2": "...", "explanation": "...", "explanation_en": "...", "severity": "medium", "confidence": 0.9}]}"""

_TYPES = {
    "inconsistency": ("consistency", L("前后数据不一致", "Inconsistent figures")),
    "calculation": ("stats", L("计算可能有误", "Possible calculation error")),
    "factual": ("facts", L("事实可能有误", "Possible factual error")),
    "logic": ("facts", L("前后逻辑矛盾", "Logical contradiction")),
}
_FALLBACK_EN = "The model flagged a possible error here. Please check this passage against your data."


def locate(text: str, quote: Optional[str]) -> Optional[tuple[int, int]]:
    """在原文里找引文的位置；先精确匹配，再忽略空白匹配一次。找不到返回 None。"""
    quote = (quote or "").strip()
    if len(quote) < 2:
        return None
    i = text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    keep = [k for k, ch in enumerate(text) if not ch.isspace()]
    squeezed = "".join(text[k] for k in keep)
    q = re.sub(r"\s+", "", quote)
    j = squeezed.find(q) if q else -1
    if j < 0:
        return None
    return keep[j], keep[j + len(q) - 1] + 1


def review(text: str) -> tuple[list[dict], str]:
    """返回 (问题列表, 状态)。状态：done / unavailable（没配大模型）/ failed。"""
    if not settings.llm_enabled:
        return [], "unavailable"
    try:
        with httpx.Client(timeout=max(settings.llm_timeout, 120)) as client:
            data = chat_json(SYSTEM, f"原文：\n{text}", max_tokens=3000, client=client)
    except Exception as exc:  # 大模型失败不影响其他检查
        log.warning("正确性检查调用大模型失败：%s", exc)
        return [], "failed"

    raw = data.get("issues") if isinstance(data, dict) else None
    issues = []
    for item in (raw or [])[:MAX_ISSUES]:
        if not isinstance(item, dict) or item.get("type") not in _TYPES:
            continue
        try:
            confidence = float(item.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        explanation = str(item.get("explanation") or "").strip()
        span = locate(text, item.get("quote"))
        if confidence < MIN_CONFIDENCE or not explanation or not span:
            continue
        category, title = _TYPES[item["type"]]
        severity = item.get("severity") if item.get("severity") in ("high", "medium", "low") else "medium"
        evidence: dict = {"confidence": round(confidence, 2)}
        other = locate(text, item.get("quote2"))
        if other and other != span:
            evidence["other"] = {"start": other[0], "end": other[1], "quote": text[other[0]:other[1]]}
        issues.append(make_issue(category, severity, title, L_safe(explanation, item.get("explanation_en"), _FALLBACK_EN),
                                 start=span[0], end=span[1], quote=text[span[0]:span[1]], evidence=evidence))
    return issues, "done"
