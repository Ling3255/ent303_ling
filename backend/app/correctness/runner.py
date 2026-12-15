"""正确性检测：统计与计算 → 一致性与事实 → 引用状态 → 图片。四项互不依赖，任何一项出错都不影响其他项。"""
from __future__ import annotations

import bisect
import logging
import time
from typing import Callable, Optional

from ..config import settings
from ..db import CorrectnessCheck, SessionLocal, utcnow
from ..i18n import L
from . import images as image_checks
from .common import CATEGORIES, SEVERITY_RANK
from .llm_review import review
from .references import check_references
from .stats import check_stats

log = logging.getLogger(__name__)

STAGES = [
    ("stats", L("统计与计算", "Statistics & calculations")),
    ("consistency", L("一致性与事实", "Consistency & facts")),
    ("references", L("引用状态", "Reference status")),
    ("images", L("图片检测", "Image screening")),
]
DISCLAIMER = L("系统只提示可能的问题，不下结论；图片检测尤其只能作为线索。请对照原文和原始数据核对。",
               "CiteCheck only flags possible problems and never gives a verdict; image screening in particular is only a lead. "
               "Please check against the original text and data.")


def stage_list() -> list[dict]:
    return [{"key": k, "label": v} for k, v in STAGES]


def build_report(text: str, page_offsets: list[int], image_items: list[dict],
                 on_stage: Callable[[str], None] = lambda _: None) -> dict:
    started = time.time()
    issues: list[dict] = []
    checks: dict = {}
    has_text = bool(text.strip())

    on_stage("stats")
    try:
        found, counts = check_stats(text)
        issues += found
        checks["stats"] = {"status": "done" if counts["tests"] or counts["percents"] else "empty", **counts}
    except Exception:
        log.exception("统计检查失败")
        checks["stats"] = {"status": "failed"}

    on_stage("consistency")
    found, status = review(text) if has_text else ([], "empty")
    issues += found
    checks["consistency"] = {"status": status}
    checks["facts"] = {"status": status}

    on_stage("references")
    try:
        found, info = check_references(text)
        issues += found
        checks["references"] = info
    except Exception:
        log.exception("引用状态检查失败")
        checks["references"] = {"status": "failed"}

    on_stage("images")
    images: list[dict] = []
    if image_items:
        try:
            found, images, info = image_checks.screen_images(image_items)
            issues += found
            checks["images"] = {"status": "done" if images else "empty", **info}
        except Exception:
            log.exception("图片检测失败")
            checks["images"] = {"status": "failed"}
    else:
        checks["images"] = {"status": "empty", "count": 0}

    for issue in issues:
        start = issue.get("start")
        issue["page"] = bisect.bisect_right(page_offsets, start) if page_offsets and start is not None else None
    issues.sort(key=lambda i: (SEVERITY_RANK[i["severity"]], i["start"] if i.get("start") is not None else 10 ** 9))
    for n, issue in enumerate(issues, 1):
        issue["id"] = f"i{n}"

    summary: dict = {s: sum(1 for i in issues if i["severity"] == s) for s in ("high", "medium", "low")}
    summary["total"] = len(issues)
    summary["by_category"] = {c: sum(1 for i in issues if i["category"] == c) for c in CATEGORIES}
    summary["duration_s"] = round(time.time() - started, 1)
    return {
        "issues": issues,
        "summary": summary,
        "checks": checks,
        "images": images,
        "engine": {"llm": settings.llm_model if settings.llm_enabled else None,
                   "image_model": settings.ai_image_model or None},
        "disclaimer": DISCLAIMER,
    }


def _set_stage(check_id: str, stage: str) -> None:
    with SessionLocal() as session:
        check = session.get(CorrectnessCheck, check_id)
        check.stage = stage
        check.status = "running"
        session.commit()


def run_correctness(check_id: str, image_items: list[dict], pdf_bytes: Optional[bytes] = None) -> None:
    """后台线程里运行。上传的 PDF 和图片只在内存里，跑完就丢弃。"""
    started = time.time()
    try:
        with SessionLocal() as session:
            check = session.get(CorrectnessCheck, check_id)
            text, offsets = check.text, check.page_offsets or []
        if pdf_bytes:
            image_items = image_checks.extract_pdf_images(pdf_bytes) + list(image_items)
        report = build_report(text, offsets, image_items, on_stage=lambda s: _set_stage(check_id, s))
        with SessionLocal() as session:
            check = session.get(CorrectnessCheck, check_id)
            check.report = report
            check.status = "done"
            check.stage = None
            check.finished_at = utcnow()
            check.duration_s = round(time.time() - started, 1)
            session.commit()
    except Exception as exc:
        log.exception("正确性检测 %s 失败", check_id)
        with SessionLocal() as session:
            check = session.get(CorrectnessCheck, check_id)
            check.status = "failed"
            check.error = str(exc)
            check.finished_at = utcnow()
            session.commit()
