"""统计与计算检查（规则，不用大模型）。

1. 检验结果：找出 APA 写法的 t / F / r / χ² / z 检验，用检验统计量和自由度重算 p 值，和文中写的 p 值比较。
   判定口径参考开源工具 statcheck（github.com/MicheleNuijten/statcheck）：考虑检验统计量的四舍五入，
   p 值对不上记为“不一致”，显著性结论也相反记为“结论相反”。
2. 百分比：找出“45/120（37.5%）”“120 名……其中 45 名（37.5%）”这样的写法，重算百分比。
"""
from __future__ import annotations

import math
import re
from typing import Optional

from scipy import stats as st

from ..i18n import L
from .common import decimals, make_issue

ALPHA = 0.05
# 只换成等长的字符，保证匹配到的位置和原文一致
_NORMALIZE = str.maketrans({"−": "-", "–": "-", "（": "(", "）": ")", "，": ",", "＝": "=", "＜": "<", "＞": ">"})

_STAT = r"(?P<stat>-?\d*\.?\d+)"
_DF = r"(?P<df1>\d+(?:\.\d+)?)"
_P = r"\s*[,;]?\s*[pP]\s*(?P<cmp><=|>=|=|<|>|≤|≥)\s*(?P<p>\d*\.\d+(?:[eE]-?\d+)?|\d+(?:[eE]-?\d+)?)"
TESTS = {
    "t": re.compile(r"(?<![A-Za-z])t\s*\(\s*" + _DF + r"\s*\)\s*=\s*" + _STAT + _P),
    "F": re.compile(r"(?<![A-Za-z])F\s*\(\s*" + _DF + r"\s*,\s*(?P<df2>\d+(?:\.\d+)?)\s*\)\s*=\s*" + _STAT + _P),
    "r": re.compile(r"(?<![A-Za-z])r\s*\(\s*" + _DF + r"\s*\)\s*=\s*" + _STAT + _P),
    "chi2": re.compile(r"(?:χ|Χ|chi|Chi|X)\s*(?:2|²|\^2|-squared?)\s*\(\s*" + _DF
                       + r"(?:\s*,\s*N\s*=\s*\d+)?\s*\)\s*=\s*" + _STAT + _P),
    "z": re.compile(r"(?<![A-Za-z])[zZ]\s*=\s*" + _STAT + _P),
}
_LABEL = {"t": "t({df1})", "F": "F({df1}, {df2})", "r": "r({df1})", "chi2": "χ²({df1})", "z": "z"}
_LESS = {"<", "<=", "≤"}
_MORE = {">", ">=", "≥"}

_PCT_EN = re.compile(r"(?<![\d.])(?P<a>\d+)\s*(?:/|of|out of)\s*(?P<b>\d+)\s*\(\s*(?P<p>\d+(?:\.\d+)?)\s*%")
_PCT_ZH = re.compile(r"(?<![\d.])(?P<b>\d+)\s*(?:名|个|人|例|位|份|篇)[^。；;\d]{0,12}?(?:其中|中)[^。；;\d]{0,6}?"
                     r"(?P<a>\d+)\s*(?:名|个|人|例|位|份|篇)?\s*\(\s*(?P<p>\d+(?:\.\d+)?)\s*%")


def p_value(kind: str, stat: float, df1: float, df2: Optional[float] = None) -> Optional[float]:
    """双尾 p 值（F 和 χ² 本身是单侧）。统计量不合法时返回 None。"""
    if kind == "t":
        return float(2 * st.t.sf(abs(stat), df1))
    if kind == "F":
        return float(st.f.sf(stat, df1, df2)) if stat >= 0 else None
    if kind == "r":
        if abs(stat) > 1:
            return None
        if abs(stat) == 1:
            return 0.0
        t = stat * math.sqrt(df1 / (1 - stat * stat))
        return float(2 * st.t.sf(abs(t), df1))
    if kind == "chi2":
        return float(st.chi2.sf(stat, df1)) if stat >= 0 else None
    if kind == "z":
        return float(2 * st.norm.sf(abs(stat)))
    return None


def _p_range(kind: str, stat_text: str, df1: float, df2: Optional[float]) -> Optional[tuple[float, float]]:
    """检验统计量按报告的小数位四舍五入，对应的 p 值区间。"""
    stat = float(stat_text)
    step = 0.5 * 10 ** -decimals(stat_text)
    sign = -1.0 if stat < 0 else 1.0
    values = [p_value(kind, sign * max(abs(stat) + d, 0.0), df1, df2) for d in (-step, step)]
    values = [v for v in values if v is not None]
    return (min(values), max(values)) if values else None


def _consistent(cmp: str, reported: float, pmin: float, pmax: float, p_decimals: int) -> bool:
    if cmp in _LESS:
        return pmin <= reported
    if cmp in _MORE:
        return pmax >= reported
    tol = 0.5 * 10 ** -p_decimals if p_decimals else 0.0
    return pmin - tol <= reported <= pmax + tol


def _reported_significant(cmp: str, p: float) -> Optional[bool]:
    if cmp in _LESS:
        return True if p <= ALPHA else None
    if cmp in _MORE:
        return False if p >= ALPHA else None
    return p < ALPHA


def _fmt(p: float) -> str:
    return f"{p:.4f}" if p >= 0.0001 else f"{p:.1e}"


def _test_issue(kind: str, m: re.Match, text: str) -> tuple[Optional[dict], bool]:
    """返回 (问题或 None, 是否成功识别为一个检验)。"""
    stat_text, p_text, cmp = m.group("stat"), m.group("p"), m.group("cmp")
    df1 = float(m.group("df1")) if "df1" in m.groupdict() and m.group("df1") else 1.0
    df2 = float(m.group("df2")) if "df2" in m.groupdict() and m.group("df2") else None
    label = _LABEL[kind].format(df1=m.group("df1") if "df1" in m.groupdict() else "", df2=df2 and m.group("df2")) + f" = {stat_text}"
    reported = float(p_text)
    span = dict(start=m.start(), end=m.end(), quote=text[m.start():m.end()])
    if reported > 1:
        return make_issue("stats", "medium", L("p 值不可能大于 1", "A p-value cannot exceed 1"),
                          L(f"文中写的是 p {cmp} {p_text}。", f"The text reports p {cmp} {p_text}."), **span), True
    if kind == "r" and abs(float(stat_text)) > 1:
        return make_issue("stats", "medium", L("相关系数超出 [-1, 1]", "Correlation outside [-1, 1]"),
                          L(f"{label}：相关系数的绝对值不可能大于 1。", f"{label}: a correlation cannot exceed 1 in absolute value."),
                          **span), True
    rng = _p_range(kind, stat_text, df1, df2)
    if rng is None:
        return None, False
    pmin, pmax = rng
    pc = p_value(kind, float(stat_text), df1, df2)
    p_dec = decimals(p_text)
    if _consistent(cmp, reported, pmin, pmax, p_dec):
        return None, True

    evidence = {"test": label, "reported": f"p {cmp} {p_text}", "recomputed": _fmt(pc), "range": [pmin, pmax]}
    base_zh = f"按 {label} 重算，双尾 p ≈ {_fmt(pc)}；文中写的是 p {cmp} {p_text}。"
    base_en = f"Recomputing {label} gives a two-tailed p ≈ {_fmt(pc)}, but the text reports p {cmp} {p_text}."
    if kind in ("t", "r", "z") and _consistent(cmp, reported, pmin / 2, pmax / 2, p_dec):
        return make_issue("stats", "low", L("p 值只在单尾检验下成立", "p-value only matches a one-tailed test"),
                          L(base_zh + "按单尾检验是对得上的；如果用的是单尾检验，请在文中写明。",
                            base_en + " It matches a one-tailed test; if that is what was used, say so in the text."),
                          evidence=evidence, **span), True
    rep_sig = _reported_significant(cmp, reported)
    if rep_sig is not None and rep_sig != (pc < ALPHA):
        return make_issue("stats", "high", L("显著性结论可能相反", "Significance conclusion may be reversed"),
                          L(base_zh + "以 α = .05 计，重算结果和文中的显著性结论相反。",
                            base_en + " At α = .05 the recomputed result reverses the stated significance."),
                          evidence=evidence, **span), True
    return make_issue("stats", "medium", L("p 值和检验统计量对不上", "p-value does not match the test statistic"),
                      L(base_zh + "可能是统计量、自由度或 p 值写错了；如果做过校正，请在文中写明。",
                        base_en + " The statistic, degrees of freedom or p-value may be mistyped; state any correction used."),
                      evidence=evidence, **span), True


def _percent_issue(m: re.Match, text: str) -> Optional[dict]:
    a, b, p_text = int(m.group("a")), int(m.group("b")), m.group("p")
    span = dict(start=m.start(), end=m.end(), quote=text[m.start():m.end()])
    if b == 0:
        return None
    if a > b:
        return make_issue("stats", "medium", L("部分大于整体", "Part is larger than the whole"),
                          L(f"{a} 大于总数 {b}，百分比不可能是 {p_text}%。", f"{a} is larger than the total {b}, so it cannot be {p_text}%."),
                          **span)
    calc = a / b * 100
    if abs(calc - float(p_text)) <= 0.5 * 10 ** -decimals(p_text) + 1e-9:
        return None
    return make_issue("stats", "medium", L("百分比算错了", "Percentage is miscalculated"),
                      L(f"{a} / {b} = {calc:.2f}%，文中写的是 {p_text}%。", f"{a} / {b} = {calc:.2f}%, but the text says {p_text}%."),
                      evidence={"reported": f"{p_text}%", "recomputed": f"{calc:.2f}%"}, **span)


def check_stats(text: str) -> tuple[list[dict], dict]:
    """返回 (问题列表, {"tests": 识别出的检验数, "percents": 识别出的百分比数})。"""
    norm = text.translate(_NORMALIZE)
    issues: list[dict] = []
    tests = 0
    for kind, pattern in TESTS.items():
        for m in pattern.finditer(norm):
            issue, recognised = _test_issue(kind, m, text)
            tests += recognised
            if issue:
                issues.append(issue)
    percents = 0
    seen: set[tuple[int, int]] = set()
    for pattern in (_PCT_EN, _PCT_ZH):
        for m in pattern.finditer(norm):
            if any(m.start() < e and s < m.end() for s, e in seen):
                continue
            seen.add((m.start(), m.end()))
            percents += 1
            issue = _percent_issue(m, text)
            if issue:
                issues.append(issue)
    return issues, {"tests": tests, "percents": percents}
