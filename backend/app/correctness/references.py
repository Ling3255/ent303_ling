"""引用状态检查：文中出现的 DOI 是否存在，是否被撤稿、发表关注声明或更正。

数据来自 Crossref（已收录 Retraction Watch 的撤稿数据，记在 updated-by 字段）和 OpenAlex 的 is_retracted。
思路参考开源工具 citeguard、Retraction-Radar。不用大模型。
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from ..i18n import L
from ..pipeline.sources import _client, _get, _Offline
from .common import make_issue

log = logging.getLogger(__name__)
MAX_DOIS = 30
# DOI 里可以有括号，但不包含空白、引号和中文标点
DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/[^\s\"'<>　-〿㐀-鿿＀-￯]+", re.I)

_RETRACTED = {"retraction", "withdrawal", "removal", "retracted"}
_CONCERN = {"expression_of_concern", "expression-of-concern", "partial_retraction"}
_CORRECTED = {"correction", "erratum", "corrigendum", "addendum", "clarification"}


def clean_doi(raw: str) -> str:
    doi = raw.rstrip(".,;:")
    for left, right in (("(", ")"), ("[", "]")):
        while doi.endswith(right) and doi.count(left) < doi.count(right):
            doi = doi[:-1].rstrip(".,;:")
    return doi


def find_dois(text: str) -> list[tuple[str, int, int]]:
    """[(doi, 开始位置, 结束位置)]，同一个 DOI 只取第一次出现。"""
    out, seen = [], set()
    for m in DOI_IN_TEXT.finditer(text):
        doi = clean_doi(m.group(0))
        if doi.lower() in seen:
            continue
        seen.add(doi.lower())
        out.append((doi, m.start(), m.start() + len(doi)))
        if len(out) >= MAX_DOIS:
            break
    return out


def _date(updated) -> str | None:
    parts = (updated or {}).get("date-parts") or [[]]
    return "-".join(str(x) for x in parts[0] if x) or None


def _status(notices: list[dict], title: str | None) -> str:
    types = {n["type"] for n in notices}
    if types & _RETRACTED or (title or "").lower().startswith("retracted"):
        return "retracted"
    if types & _CONCERN:
        return "concern"
    if types & _CORRECTED:
        return "corrected"
    return "clear"


def lookup(doi: str) -> dict:
    """status：retracted / concern / corrected / clear / not_found / unknown（查询失败）。"""
    result = {"doi": doi, "status": "unknown", "title": None, "notices": []}
    try:
        with _client() as client:
            r = _get(client, f"https://api.crossref.org/works/{doi}")
            if r.status_code == 404:
                result["status"] = "not_found"
            else:
                r.raise_for_status()
                msg = r.json()["message"]
                result["title"] = (msg.get("title") or [None])[0]
                result["notices"] = [{"type": (u.get("type") or "").lower(), "doi": u.get("DOI"),
                                      "source": u.get("source"), "date": _date(u.get("updated"))}
                                     for u in msg.get("updated-by") or []]
                result["status"] = _status(result["notices"], result["title"])
            if result["status"] in ("clear", "not_found"):
                # OpenAlex 再查一次：Crossref 偶尔漏记撤稿；DataCite 注册的 DOI（如 arXiv）Crossref 查不到
                try:
                    r2 = _get(client, f"https://api.openalex.org/works/doi:{doi}")
                    if r2.status_code == 200:
                        work = r2.json()
                        result["title"] = result["title"] or work.get("title")
                        if work.get("is_retracted"):
                            result["status"] = "retracted"
                            result["notices"].append({"type": "retraction", "source": "openalex"})
                        elif result["status"] == "not_found":
                            result["status"] = "clear"
                except Exception as exc:
                    log.info("OpenAlex 查询 %s 失败：%s", doi, exc)
    except _Offline:
        pass
    except Exception as exc:
        log.warning("Crossref 查询 %s 失败：%s", doi, exc)
        result["status"] = "unknown"
    return result


_ISSUES = {
    "retracted": ("high", L("引用了已撤稿的论文", "Cites a retracted paper"),
                  "在 Crossref / OpenAlex 中有撤稿记录，不应再作为证据引用。",
                  "has a retraction record in Crossref / OpenAlex and should not be cited as evidence."),
    "concern": ("medium", L("引用的论文有关注声明", "Cited paper has an expression of concern"),
                "被期刊发表了关注声明（expression of concern），引用前请确认结论是否仍然可靠。",
                "has an expression of concern from the journal; check whether its findings still hold before citing it."),
    "corrected": ("low", L("引用的论文发布过更正", "Cited paper has a correction"),
                  "发布过更正，请确认引用的数字或结论是更正后的版本。",
                  "has a published correction; make sure the figures you cite are from the corrected version."),
    "not_found": ("medium", L("DOI 查不到", "DOI not found"),
                  "在 Crossref 和 OpenAlex 中都查不到，可能写错了，也可能是编造的引用。",
                  "cannot be found in Crossref or OpenAlex; it may be mistyped or fabricated."),
}


def check_references(text: str) -> tuple[list[dict], dict]:
    """返回 (问题列表, 检查信息)。信息里的 status：done / empty（文中没有 DOI）/ failed（全部查询失败）。"""
    found = find_dois(text)
    if not found:
        return [], {"status": "empty", "dois": 0}
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lookup, [doi for doi, _, _ in found]))
    issues = []
    for (doi, start, end), res in zip(found, results):
        if res["status"] not in _ISSUES:
            continue
        severity, title, zh, en = _ISSUES[res["status"]]
        name = f"DOI {doi}" + (f"（{res['title']}）" if res["title"] else "")
        name_en = f"DOI {doi}" + (f" ({res['title']})" if res["title"] else "")
        issues.append(make_issue("references", severity, title, L(f"{name}{zh}", f"{name_en} {en}"),
                                 start=start, end=end, quote=text[start:end],
                                 evidence={"doi": doi, "url": f"https://doi.org/{doi}", "title": res["title"],
                                           "notices": res["notices"], "status": res["status"]}))
    status = "failed" if all(r["status"] == "unknown" for r in results) else "done"
    return issues, {"status": status, "dois": len(found),
                    "checked": [{"doi": r["doi"], "status": r["status"]} for r in results]}
