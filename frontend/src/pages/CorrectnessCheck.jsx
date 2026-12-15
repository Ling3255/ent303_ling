import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useI18n } from "../i18n.jsx";
import { CATEGORIES } from "../correctnessLabels.js";

const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/tiff", "image/bmp"];
const EXAMPLE = {
  zh: "我们招募了 120 名研究生，其中 45 名（40.0%）表示每周至少使用一次 AI 写作工具。使用组的写作得分显著高于未使用组，t(118) = 1.20, p < .05。不同年级之间的差异也显著，F(2, 117) = 3.50, p = .03。摘要中报告共有 120 名参与者，但第三节写到参与者共 150 名。这一结论与 Wakefield 等人的研究一致（doi:10.1016/S0140-6736(97)11096-0）。",
  en: "Of the 120 graduate students we recruited, 45 of 120 (40.0%) used an AI writing tool at least weekly. Users scored significantly higher than non-users, t(118) = 1.20, p < .05. Differences across year groups were also significant, F(2, 117) = 3.50, p = .03. The abstract reports 120 participants, but Section 3 states that 150 participants took part. This agrees with Wakefield et al. (doi:10.1016/S0140-6736(97)11096-0).",
};

export default function CorrectnessCheck() {
  const navigate = useNavigate();
  const { t, lang } = useI18n();
  const { user, config, openLogin, refresh } = useAuth();
  const needLogin = config?.required && !user;
  const [mode, setMode] = useState("text");
  const [text, setText] = useState("");
  const [pdf, setPdf] = useState(null);
  const [images, setImages] = useState([]); // [{key, file, url}]
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [health, setHealth] = useState(null);
  const imagesRef = useRef(images);
  imagesRef.current = images;

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ ok: false }));
  }, []);
  // 离开页面时释放预览图
  useEffect(() => () => imagesRef.current.forEach((i) => URL.revokeObjectURL(i.url)), []);

  const maxChars = health?.correctness?.max_chars || 30000;
  const maxImages = health?.correctness?.max_images || 10;

  function addImages(files) {
    setError("");
    const merged = [...images];
    for (const file of Array.from(files || [])) {
      if (!IMAGE_TYPES.includes(file.type)) {
        setError(t("cc.notImage", { name: file.name }));
        continue;
      }
      const key = `${file.name}-${file.size}-${file.lastModified}`;
      if (merged.length >= maxImages || merged.some((m) => m.key === key)) continue;
      merged.push({ key, file, url: URL.createObjectURL(file) });
    }
    setImages(merged);
  }

  function removeImage(key) {
    const target = images.find((i) => i.key === key);
    if (target) URL.revokeObjectURL(target.url);
    setImages(images.filter((i) => i.key !== key));
  }

  function pickPdf(files) {
    const file = Array.from(files || [])[0];
    if (!file) return;
    if (file.type && file.type !== "application/pdf") {
      setError(t("cc.notPdf", { name: file.name }));
      return;
    }
    setError("");
    setPdf(file);
  }

  async function onStart() {
    if (needLogin) return openLogin();
    const form = new FormData();
    if (mode === "pdf" && pdf) form.append("pdf", pdf);
    else form.append("text", text);
    images.forEach((i) => form.append("images", i.file));
    setBusy(true);
    setError("");
    try {
      const result = await api.createCorrectness(form);
      refresh();
      navigate(`/correctness/${result.id}`);
    } catch (e) {
      if (e.status === 401) openLogin();
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const hasContent = mode === "pdf" ? !!pdf : !!text.trim();
  const tooLong = mode === "text" && text.length > maxChars;
  const canStart = (hasContent || images.length > 0) && !tooLong && !busy;
  const llm = !!health?.llm;
  const willRun = [
    { key: "stats", on: hasContent },
    { key: "consistency", on: hasContent && llm },
    { key: "facts", on: hasContent && llm },
    { key: "references", on: hasContent },
    { key: "images", on: images.length > 0 || (mode === "pdf" && !!pdf) },
  ];
  const blocker = !hasContent && !images.length ? t("cc.block.empty") : tooLong ? t("home.block.tooLong", { max: maxChars }) : t("cc.ready");

  return (
    <div className="new-check correctness-page">
      <section className="hero">
        <h1>{t("cc.hero")}</h1>
        <p>{t("cc.heroSub")}</p>
        <div className="cat-intro">
          {CATEGORIES.map((c) => (
            <div key={c.key} className="cat-chip">
              <span className="cat-icon" aria-hidden="true">
                {c.icon}
              </span>
              <div>
                <strong>{t(`cc.cat.${c.key}`)}</strong>
                <div>{t(`cc.catText.${c.key}`)}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {health && (!health.ok || !health.llm) && (
        <div className="notice" role="status">{health.ok === false ? t("home.noBackend") : t("cc.rulesMode")}</div>
      )}

      <div className="compose">
        <div className="compose-main">
          <section className="card step-card">
            <div className="card-head example-card-head">
              <h2>
                <span className={`step ${hasContent ? "done" : ""}`}>{hasContent ? "✓" : 1}</span> {t("cc.step1")}
              </h2>
              <div className="segmented" role="group" aria-label={t("cc.step1")}>
                <button type="button" className={mode === "text" ? "on" : ""} aria-pressed={mode === "text"} onClick={() => setMode("text")}>
                  {t("cc.modeText")}
                </button>
                <button type="button" className={mode === "pdf" ? "on" : ""} aria-pressed={mode === "pdf"} onClick={() => setMode("pdf")}>
                  {t("cc.modePdf")}
                </button>
              </div>
            </div>
            {mode === "text" ? (
              <>
                <textarea
                  value={text}
                  aria-label={t("cc.step1")}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={t("cc.textPlaceholder")}
                  rows={9}
                />
                <div className="field-foot">
                  <button type="button" className="link small" onClick={() => setText(EXAMPLE[lang])}>
                    {t("cc.example")}
                  </button>
                  <span className={`counter ${tooLong ? "over" : ""}`}>
                    {text.length} / {maxChars}
                  </span>
                </div>
              </>
            ) : (
              <>
                <DropZone accept="application/pdf" onFiles={pickPdf} title={t("cc.pdfDrop")} hint={t("cc.pdfHint", { n: maxChars })} />
                {pdf && (
                  <div className="file-pill">
                    <span className="file-icon">PDF</span>
                    <span className="file-name" title={pdf.name}>
                      {pdf.name}
                    </span>
                    <span className="hint">{(pdf.size / 1024 / 1024).toFixed(1)} MB</span>
                    <button type="button" className="icon-btn" aria-label={`${t("home.remove")}: ${pdf.name}`} onClick={() => setPdf(null)}>
                      ×
                    </button>
                  </div>
                )}
              </>
            )}
          </section>

          <section className="card step-card">
            <div className="card-head">
              <h2>
                <span className={`step ${images.length ? "done" : ""}`}>{images.length ? "✓" : 2}</span> {t("cc.step2")}
                <span className="optional">{t("cc.optional")}</span>
              </h2>
              <span className="hint">{t("cc.imageCount", { n: images.length, max: maxImages })}</span>
            </div>
            <DropZone
              accept={IMAGE_TYPES.join(",")}
              multiple
              onFiles={addImages}
              title={t("cc.imageDrop")}
              hint={t("cc.imageHint")}
              disabled={images.length >= maxImages}
            />
            {images.length > 0 && (
              <ul className="thumb-grid">
                {images.map((i) => (
                  <li key={i.key} className="thumb">
                    <img src={i.url} alt={i.file.name} />
                    <span className="thumb-name" title={i.file.name}>
                      {i.file.name}
                    </span>
                    <button type="button" className="thumb-remove" aria-label={`${t("home.remove")}: ${i.file.name}`} onClick={() => removeImage(i.key)}>
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <aside className="compose-side">
          <div className="card side-card">
            <h3>{t("cc.willRun")}</h3>
            <ul className="checklist">
              {willRun.map((w) => (
                <li key={w.key} className={w.on ? "done" : ""}>
                  <span className="check-dot">{w.on ? "✓" : "–"}</span>
                  {t(`cc.cat.${w.key}`)}
                </li>
              ))}
            </ul>
            {error && <div className="error" role="alert">{error}</div>}
            <button className="primary block" onClick={onStart} disabled={!canStart}>
              {busy ? t("home.starting") : needLogin ? t("home.loginToStart") : t("cc.start")}
            </button>
            <p className="hint center" aria-live="polite">{blocker}</p>
            {user?.quota && <p className="hint center">{t("home.quotaLeft", { n: Math.max(0, user.quota - user.used) })}</p>}
          </div>
        </aside>
      </div>
    </div>
  );
}

function DropZone({ accept, multiple = false, onFiles, title, hint, disabled = false }) {
  const { t } = useI18n();
  const input = useRef(null);
  const [over, setOver] = useState(false);
  return (
    <label
      className={`dropzone ${over ? "over" : ""} ${disabled ? "disabled" : ""}`}
      tabIndex={disabled ? -1 : 0}
      onKeyDown={(e) => {
        if (!disabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          input.current?.click();
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!disabled) onFiles(e.dataTransfer.files);
      }}
    >
      <input
        ref={input}
        type="file"
        accept={accept}
        multiple={multiple}
        tabIndex={-1}
        disabled={disabled}
        onChange={(e) => {
          onFiles(e.target.files);
          e.target.value = "";
        }}
      />
      <span className="drop-icon">⤓</span>
      <span>
        {title}
        <u>{t("home.dropClick")}</u>
      </span>
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}
