"""CiteCheck 后端接口。启动：uvicorn app.main:app --reload；接口文档见 /docs。"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import auth, services
from .config import settings
from .correctness import runner as correctness
from .correctness.pdftext import pdf_text
from .db import Check, CorrectnessCheck, Feedback, Paper, User, get_session, init_db
from .i18n import L
from .pipeline.legacy import upgrade_report
from .pipeline.runner import paper_summary, run_check, stage_list
from .pipeline.sentences import split_and_flag

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
check_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="check")
MAX_PDF_BYTES = 40 * 1024 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    services.start_cleanup_thread()
    yield


app = FastAPI(title="CiteCheck API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


# ---------------- 请求体 ----------------
class SplitIn(BaseModel):
    text: str


class IdentifierIn(BaseModel):
    identifier: str = Field(..., description="DOI、arXiv 编号或论文标题")


class EmailIn(BaseModel):
    email: str
    lang: Literal["zh", "en"] = "zh"


class VerifyIn(BaseModel):
    email: str
    code: str


class SentenceChoice(BaseModel):
    idx: int
    selected: bool


class CheckIn(BaseModel):
    text: str
    paper_ids: list[str]
    sentences: Optional[list[SentenceChoice]] = None


class FeedbackIn(BaseModel):
    sentence_idx: int
    layer: Literal["source", "support", "comparability"]
    system_label: Optional[str] = None
    reason: str = Field(..., min_length=2, max_length=2000)


def _check_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise HTTPException(400, L("请先粘贴要检查的文字。", "Please paste the text to check first."))
    if len(text) > settings.max_text_chars:
        raise HTTPException(400, L(f"文字最多 {settings.max_text_chars} 字，当前 {len(text)} 字。",
                                  f"Text is limited to {settings.max_text_chars} characters (currently {len(text)})."))
    return text


# ---------------- 接口 ----------------
@app.get("/api/health")
def health():
    return {
        "ok": True,
        "llm": settings.llm_model if settings.llm_enabled else None,
        "grobid": bool(settings.grobid_url),
        "embedding": settings.embedding_backend,
        "limits": {"max_text_chars": settings.max_text_chars, "max_papers": settings.max_papers},
        "auth": {"required": settings.auth_required, "domains": settings.allowed_email_domains,
                 "monthly_quota": settings.monthly_quota},
        "stages": stage_list(),
        "correctness": {"max_chars": settings.max_correctness_chars, "max_images": settings.max_images,
                        "image_model": settings.ai_image_model or None},
    }


@app.post("/api/auth/request-code")
def auth_request_code(body: EmailIn, session: Session = Depends(get_session)):
    return auth.request_code(session, body.email, body.lang)


@app.post("/api/auth/verify")
def auth_verify(body: VerifyIn, session: Session = Depends(get_session)):
    return auth.verify_code(session, body.email, body.code)


@app.post("/api/auth/logout")
def auth_logout(authorization: Optional[str] = Header(None), session: Session = Depends(get_session)):
    auth.logout(session, auth._token(authorization))
    return {"ok": True}


@app.get("/api/me")
def me(user: Optional[User] = Depends(auth.current_user), session: Session = Depends(get_session)):
    if not user:
        raise HTTPException(401, L("未登录。", "Not logged in."))
    return auth.user_info(session, user)


@app.get("/api/me/checks")
def my_checks(user: Optional[User] = Depends(auth.current_user), session: Session = Depends(get_session)):
    if not user:
        raise HTTPException(401, L("未登录。", "Not logged in."))
    rows = session.scalars(select(Check).where(Check.user_id == user.id).order_by(Check.created_at.desc()).limit(50)).all()
    items = [{"id": c.id, "kind": "cite", "status": c.status, "created_at": c.created_at.isoformat(), "preview": c.text[:80],
              "summary": (c.report or {}).get("summary")} for c in rows]
    extra = session.scalars(select(CorrectnessCheck).where(CorrectnessCheck.user_id == user.id)
                            .order_by(CorrectnessCheck.created_at.desc()).limit(50)).all()
    items += [{"id": c.id, "kind": "correctness", "status": c.status, "created_at": c.created_at.isoformat(),
               "preview": c.filename or c.text[:80], "summary": (c.report or {}).get("summary")} for c in extra]
    items.sort(key=lambda r: r["created_at"], reverse=True)
    return items[:50]


@app.post("/api/split")
def split(body: SplitIn):
    return {"sentences": split_and_flag(_check_text(body.text))}


@app.post("/api/papers/identifier")
def add_paper_identifier(body: IdentifierIn, session: Session = Depends(get_session)):
    if not body.identifier.strip():
        raise HTTPException(400, L("请填写 DOI、arXiv 编号或论文标题。", "Please enter a DOI, arXiv ID or paper title."))
    return paper_summary(services.add_by_identifier(session, body.identifier))


@app.post("/api/papers/upload")
async def add_paper_upload(file: UploadFile = File(...), session: Session = Depends(get_session)):
    data = await file.read()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(400, L("PDF 不能超过 40 MB。", "PDF must be smaller than 40 MB."))
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, L("上传的文件不是 PDF。", "The uploaded file is not a PDF."))
    return paper_summary(services.add_by_upload(session, data))


@app.get("/api/papers/{paper_id}")
def get_paper(paper_id: str, session: Session = Depends(get_session)):
    paper = session.get(Paper, paper_id)
    if not paper:
        raise HTTPException(404, L("找不到这篇论文。", "Paper not found."))
    return paper_summary(paper)


@app.get("/api/papers/{paper_id}/pdf")
def get_paper_pdf(paper_id: str, session: Session = Depends(get_session)):
    paper = session.get(Paper, paper_id)
    if not paper or not paper.pdf_path or not Path(paper.pdf_path).exists():
        raise HTTPException(404, L("这篇论文的 PDF 已删除或不存在（上传的文件保留 7 天）。",
                              "The PDF has been deleted or does not exist (uploads are kept for 7 days)."))
    return FileResponse(paper.pdf_path, media_type="application/pdf")


@app.post("/api/checks")
def create_check(body: CheckIn, session: Session = Depends(get_session),
                 user: Optional[User] = Depends(auth.current_user)):
    text = _check_text(body.text)
    auth.require_quota(session, user)
    if not body.paper_ids:
        raise HTTPException(400, L("请至少添加一篇论文。", "Please add at least one paper."))
    if len(body.paper_ids) > settings.max_papers:
        raise HTTPException(400, L(f"每次最多 {settings.max_papers} 篇论文。", f"At most {settings.max_papers} papers per check."))
    for pid in body.paper_ids:
        if not session.get(Paper, pid):
            raise HTTPException(400, L(f"论文 {pid} 不存在。", f"Paper {pid} does not exist."))

    sentences = split_and_flag(text)
    if body.sentences is not None:
        chosen = {c.idx: c.selected for c in body.sentences}
        for s in sentences:
            s["selected"] = chosen.get(s["idx"], s["suggested"])
    else:
        for s in sentences:
            s["selected"] = s["suggested"]

    check = Check(text=text, sentences=sentences, paper_ids=list(dict.fromkeys(body.paper_ids)), status="queued",
                  user_id=user.id if user else None)
    session.add(check)
    session.commit()
    check_executor.submit(run_check, check.id)
    return {"id": check.id}


@app.get("/api/checks/{check_id}")
def get_check(check_id: str, session: Session = Depends(get_session)):
    check = session.get(Check, check_id)
    if not check:
        raise HTTPException(404, L("找不到这次检查。", "Check not found."))
    return {
        "id": check.id,
        "status": check.status,
        "stage": check.stage,
        "stages": stage_list(),
        "error": check.error,
        "text": check.text,
        "created_at": check.created_at.isoformat() if check.created_at else None,
        "duration_s": check.duration_s,
        "report": upgrade_report(check.report),
    }


@app.post("/api/checks/{check_id}/feedback")
def add_feedback(check_id: str, body: FeedbackIn, session: Session = Depends(get_session),
                 user: Optional[User] = Depends(auth.current_user)):
    if not session.get(Check, check_id):
        raise HTTPException(404, L("找不到这次检查。", "Check not found."))
    fb = Feedback(check_id=check_id, user_id=user.id if user else None, sentence_idx=body.sentence_idx, layer=body.layer,
                  system_label=body.system_label, reason=body.reason.strip())
    session.add(fb)
    session.commit()
    return {"ok": True, "id": fb.id}


# ---------------- 正确性检测 ----------------
@app.post("/api/correctness")
async def create_correctness(text: str = Form(""), pdf: Optional[UploadFile] = File(None),
                             images: Optional[list[UploadFile]] = File(None),
                             session: Session = Depends(get_session),
                             user: Optional[User] = Depends(auth.current_user)):
    auth.require_quota(session, user)
    limit = settings.max_correctness_chars
    source, filename, offsets, truncated, pdf_bytes = "text", None, [], False, None
    if pdf is not None and pdf.filename:
        pdf_bytes = await pdf.read()
        if len(pdf_bytes) > MAX_PDF_BYTES:
            raise HTTPException(400, L("PDF 不能超过 40 MB。", "PDF must be smaller than 40 MB."))
        if not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(400, L("上传的文件不是 PDF。", "The uploaded file is not a PDF."))
        try:
            body, offsets = pdf_text(pdf_bytes)
        except Exception:
            raise HTTPException(400, L("PDF 无法读取，可能已损坏或加密。", "The PDF cannot be read; it may be damaged or encrypted."))
        if not body.strip():
            raise HTTPException(400, L("PDF 中没有可读取的文字（可能是扫描件）。", "The PDF contains no readable text (possibly a scan)."))
        source, filename = "pdf", pdf.filename[:255]
        if len(body) > limit:
            body, truncated = body[:limit], True
    else:
        body = text.strip()
        if len(body) > limit:
            raise HTTPException(400, L(f"文字最多 {limit} 字，当前 {len(body)} 字；更长的文章请上传 PDF。",
                                      f"Text is limited to {limit} characters (currently {len(body)}); upload a PDF for longer papers."))

    uploads = [f for f in (images or []) if f is not None and f.filename]
    if len(uploads) > settings.max_images:
        raise HTTPException(400, L(f"每次最多 {settings.max_images} 张图片。", f"At most {settings.max_images} images per check."))
    image_items = []
    for f in uploads:
        data = await f.read()
        if len(data) > settings.max_image_bytes:
            raise HTTPException(400, L(f"图片 {f.filename} 超过 10 MB。", f"Image {f.filename} is larger than 10 MB."))
        image_items.append({"name": f.filename[:120], "data": data, "source": L("上传的图片", "Uploaded image")})
    if not body and not image_items:
        raise HTTPException(400, L("请粘贴文字、上传 PDF，或至少上传一张图片。", "Paste some text, upload a PDF, or add at least one image."))

    check = CorrectnessCheck(text=body, source=source, filename=filename, page_offsets=offsets, truncated=truncated,
                             n_images=len(image_items), status="queued", user_id=user.id if user else None)
    session.add(check)
    session.commit()
    check_executor.submit(correctness.run_correctness, check.id, image_items, pdf_bytes)
    return {"id": check.id}


@app.get("/api/correctness/{check_id}")
def get_correctness(check_id: str, session: Session = Depends(get_session)):
    check = session.get(CorrectnessCheck, check_id)
    if not check:
        raise HTTPException(404, L("找不到这次检测。", "Check not found."))
    return {
        "id": check.id,
        "status": check.status,
        "stage": check.stage,
        "stages": correctness.stage_list(),
        "error": check.error,
        "text": check.text,
        "source": check.source,
        "filename": check.filename,
        "truncated": check.truncated,
        "created_at": check.created_at.isoformat() if check.created_at else None,
        "duration_s": check.duration_s,
        "report": check.report,
    }
