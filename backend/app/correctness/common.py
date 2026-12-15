"""正确性检测的公共结构：每个问题是一个 dict，前端按 category / severity 展示。"""
from __future__ import annotations

from typing import Optional

# 数据一致性 / 统计与计算 / 事实与逻辑 / 引用状态 / 图片
CATEGORIES = ("consistency", "stats", "facts", "references", "images")
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


def make_issue(category: str, severity: str, title: dict, detail: dict, *, start: Optional[int] = None,
               end: Optional[int] = None, quote: Optional[str] = None, evidence: Optional[dict] = None,
               image_ids: Optional[list[str]] = None) -> dict:
    return {"category": category, "severity": severity, "title": title, "detail": detail,
            "start": start, "end": end, "quote": quote, "evidence": evidence or {}, "image_ids": image_ids or []}


def decimals(number: str) -> int:
    """数字字符串的小数位数，用来判断四舍五入的容差：'0.030' → 3。"""
    mantissa = number.lower().split("e")[0]
    return len(mantissa.split(".")[1]) if "." in mantissa else 0
