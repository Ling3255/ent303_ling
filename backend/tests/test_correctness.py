"""正确性检测：离线、不调用大模型。"""
import io
import random
import time

from fastapi.testclient import TestClient
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from app.correctness.images import screen_images
from app.correctness.llm_review import locate
from app.correctness.references import check_references, clean_doi, find_dois
from app.correctness.runner import build_report
from app.correctness.stats import check_stats
from app.i18n import L, has_cjk
from app.main import app


# ---------- 统计检验 ----------
def test_consistent_results_are_not_flagged():
    issues, counts = check_stats("t(28) = 2.20, p < .05; F(2, 117) = 3.50, p = .03; χ2(1) = 3.84, p = .05")
    assert counts["tests"] == 3
    assert issues == []


def test_reversed_significance_is_high():
    issues, counts = check_stats("使用组得分更高，t(118) = 1.20, p < .05。")
    assert counts["tests"] == 1
    assert len(issues) == 1
    assert issues[0]["severity"] == "high" and issues[0]["category"] == "stats"
    assert issues[0]["quote"].startswith("t(118)")


def test_mismatched_p_is_medium():
    issues, _ = check_stats("The effect was significant, t(30) = 2.10, p = .03.")
    assert [i["severity"] for i in issues] == ["medium"]
    assert issues[0]["evidence"]["reported"] == "p = .03"


def test_impossible_values():
    issues, _ = check_stats("r(40) = 1.20, p < .001 and z = 2.00, p = 1.50")
    assert len(issues) == 2


# ---------- 百分比 ----------
def test_percentages():
    text = "Of the participants, 45 of 120 (37.5%) agreed and 30/120 (30.0%) disagreed. 共 120 名研究生，其中 45 名（40.0%）使用过。"
    issues, counts = check_stats(text)
    assert counts["percents"] == 3
    assert len(issues) == 2
    assert all(i["title"]["en"] == "Percentage is miscalculated" for i in issues)


# ---------- 引用状态 ----------
def test_doi_cleanup():
    assert clean_doi("10.1016/S0140-6736(97)11096-0).") == "10.1016/S0140-6736(97)11096-0"
    found = find_dois("见 doi:10.1016/S0140-6736(97)11096-0）。另见 https://doi.org/10.1000/ABC.123, 以及 10.1000/abc.123")
    assert [d[0] for d in found] == ["10.1016/S0140-6736(97)11096-0", "10.1000/ABC.123"]


def test_references_offline():
    issues, info = check_references("doi:10.1000/xyz123")
    assert issues == [] and info["status"] == "failed" and info["dois"] == 1
    assert check_references("没有 DOI")[1]["status"] == "empty"


# ---------- 大模型引文定位 ----------
def test_locate_ignores_whitespace():
    text = "样本量为 120 名。\n后文写成 150 名。"
    start = text.index("后文")
    assert locate(text, "后文写成150名") == (start, text.index("名。", start) + 1)
    assert locate(text, "原文没有这句") is None


# ---------- 图片 ----------
def _noise(seed, size=(200, 160)):
    rng = random.Random(seed)
    im = Image.new("L", size)
    im.putdata([rng.randrange(256) for _ in range(size[0] * size[1])])
    return im.convert("RGB")


def _png(im, info=None):
    buf = io.BytesIO()
    if info is None:
        im.save(buf, "PNG")
    else:
        im.save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def _image_items():
    a = _noise(1)
    meta = PngInfo()
    meta.add_text("parameters", "a cell under a microscope, Steps: 20, Sampler: Euler a, Model: sdxl")
    src = L("上传的图片", "Uploaded image")
    return [{"name": "a.png", "data": _png(a), "source": src},
            {"name": "b.png", "data": _png(ImageOps.mirror(a)), "source": src},
            {"name": "c.png", "data": _png(_noise(2), meta), "source": src},
            {"name": "tiny.png", "data": _png(_noise(3, (40, 40))), "source": src}]


def test_images_duplicate_and_metadata():
    issues, records, info = screen_images(_image_items())
    assert info["count"] == 3  # 太小的图跳过
    assert all(r["thumb"].startswith("data:image/jpeg;base64,") for r in records)
    dup = [i for i in issues if "transform" in i["evidence"]]
    assert len(dup) == 1
    assert dup[0]["evidence"]["transform"] == "mirror" and set(dup[0]["image_ids"]) == {"img1", "img2"}
    ai = [i for i in issues if i["severity"] == "high"]
    assert len(ai) == 1 and ai[0]["image_ids"] == ["img3"]


# ---------- 报告与接口 ----------
CONTENT_KEYS = {"quote", "title", "name", "thumb", "text"}


def _no_chinese_in_english(node, path="report"):
    if isinstance(node, dict):
        if set(node) == {"zh", "en"}:
            assert not has_cjk(node["en"]), f"{path}.en 含中文：{node['en']}"
            return
        for k, v in node.items():
            if k not in CONTENT_KEYS:
                _no_chinese_in_english(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _no_chinese_in_english(v, f"{path}[{i}]")


def test_report_structure_and_english():
    text = "第 1 页：共 120 名研究生，其中 45 名（40.0%）使用过。\n\n第 2 页：t(118) = 1.20, p < .05。"
    report = build_report(text, [0, text.index("第 2 页")], _image_items())
    assert report["summary"] == {**report["summary"], "high": 2, "medium": 2, "low": 0, "total": 4}
    assert report["summary"]["by_category"]["images"] == 2
    assert [i["id"] for i in report["issues"]] == ["i1", "i2", "i3", "i4"]
    pages = {i["category"]: i["page"] for i in report["issues"] if i["start"] is not None and i["severity"] == "high"}
    assert pages == {"stats": 2}
    assert report["checks"]["consistency"]["status"] == "unavailable"
    _no_chinese_in_english(report)


def test_api_runs_rule_checks():
    client = TestClient(app)
    r = client.post("/api/correctness", data={"text": "t(118) = 1.20, p < .05。共 120 名研究生，其中 45 名（40.0%）使用过。"})
    assert r.status_code == 200, r.text
    check_id = r.json()["id"]
    body = {}
    for _ in range(100):
        body = client.get(f"/api/correctness/{check_id}").json()
        if body["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert body["status"] == "done", body
    summary = body["report"]["summary"]
    assert summary["high"] == 1 and summary["medium"] == 1
    assert body["report"]["checks"]["images"]["status"] == "empty"


def test_api_with_image_upload():
    client = TestClient(app)
    files = [("images", (it["name"], it["data"], "image/png")) for it in _image_items()[:2]]
    r = client.post("/api/correctness", data={"text": ""}, files=files)
    assert r.status_code == 200, r.text
    check_id = r.json()["id"]
    body = {}
    for _ in range(100):
        body = client.get(f"/api/correctness/{check_id}").json()
        if body["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert body["status"] == "done", body
    assert body["report"]["summary"]["by_category"]["images"] == 1


def test_api_rejects_empty_input():
    r = TestClient(app).post("/api/correctness", data={"text": "   "})
    assert r.status_code == 400
