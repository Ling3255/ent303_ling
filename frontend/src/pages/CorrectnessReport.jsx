import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { CATEGORIES, SEVERITIES, SEVERITY_COLOR, SEVERITY_RANK, checkNote } from "../correctnessLabels.js";

export default function CorrectnessReport() {
  const { id } = useParams();
  const { t, tx, locale } = useI18n();
  const [check, setCheck] = useState(null);
  const [error, setError] = useState("");
  const [category, setCategory] = useState("all");
  const [severity, setSeverity] = useState("all");
  const [active, setActive] = useState(null);

  useEffect(() => {
    let timer;
    let cancelled = false;
    async function poll() {
      try {
        const data = await api.correctness(id);
        if (cancelled) return;
        setCheck(data);
        if (data.status === "queued" || data.status === "running") timer = setTimeout(poll, 1000);
      } catch (e) {
        if (!cancelled) setError(e.message);
      }
    }
    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [id]);

  const report = check?.report;
  const issues = useMemo(() => report?.issues || [], [report]);
  const visible = useMemo(
    () => issues.filter((i) => (category === "all" || i.category === category) && (severity === "all" || i.severity === severity)),
    [issues, category, severity],
  );
  const visibleIds = useMemo(() => new Set(visible.map((i) => i.id)), [visible]);
  const imagesById = useMemo(() => Object.fromEntries((report?.images || []).map((im) => [im.id, im])), [report]);
  const flaggedImages = useMemo(() => new Set(issues.flatMap((i) => i.image_ids || [])), [issues]);

  if (error) return <div className="error" role="alert">{error}</div>;
  if (!check) return <div className="card skeleton">{t("rep.loading")}</div>;
  if (check.status === "failed")
    return (
      <div className="card narrow">
        <h2>{t("rep.failed")}</h2>
        <p className="error" role="alert">{check.error}</p>
        <Link to="/correctness" className="button primary">
          {t("rep.retry")}
        </Link>
      </div>
    );
  if (!report) return <Progress check={check} />;

  const { summary, checks } = report;
  const pickIssue = (issueId) => {
    setActive(issueId);
    document.getElementById(`span-${issueId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const pickFromText = (issueId) => {
    if (!visibleIds.has(issueId)) {
      setCategory("all");
      setSeverity("all");
    }
    setActive(issueId);
    setTimeout(() => document.getElementById(`issue-${issueId}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 0);
  };
  const filtered = category !== "all" || severity !== "all";

  return (
    <div className="report cc-report">
      <div className="report-head">
        <div>
          <h1>{t("cc.repTitle")}</h1>
          <div className="muted small">
            {t("cc.repMeta", {
              time: new Date(check.created_at).toLocaleString(locale),
              chars: check.text.length,
              imgs: report.images.length,
              s: summary.duration_s,
            })}
            {check.filename ? ` · ${check.filename}` : ""}
          </div>
        </div>
        <div className="head-actions">
          <Link to="/correctness" className="button ghost">
            {t("rep.new")}
          </Link>
          <button type="button" className="button primary" onClick={() => window.print()}>
            {t("cc.print")}
          </button>
        </div>
      </div>

      <div className="stats" role="group" aria-label={t("cc.filterSeverity")}>
        {SEVERITIES.map((s) => (
          <button
            key={s}
            className={`stat ${SEVERITY_COLOR[s]} ${severity === s ? "active" : ""}`}
            onClick={() => setSeverity(severity === s ? "all" : s)}
            disabled={!summary[s]}
            aria-pressed={severity === s}
          >
            <span className="stat-n">{summary[s]}</span>
            <span className="stat-label">
              <span className={`dot ${SEVERITY_COLOR[s]}`} /> {t(`cc.sev.${s}`)}
            </span>
          </button>
        ))}
      </div>

      <div className="banner">
        <span>{tx(report.disclaimer)}</span>
        {check.truncated && <span className="banner-warn">{t("cc.truncated", { n: check.text.length })}</span>}
        {!report.engine?.llm && <span className="banner-warn">{t("cc.rulesModeRep")}</span>}
      </div>

      <div className="check-strip" role="group" aria-label={t("mod.label")}>
        {CATEGORIES.map((c) => {
          const st = checks[c.key] || {};
          const n = summary.by_category?.[c.key] || 0;
          return (
            <button
              key={c.key}
              type="button"
              className={`check-cell ${st.status || ""} ${category === c.key ? "active" : ""}`}
              onClick={() => setCategory(category === c.key ? "all" : c.key)}
              aria-pressed={category === c.key}
            >
              <span className="cat-icon small" aria-hidden="true">
                {c.icon}
              </span>
              <span className="check-cell-body">
                <strong>
                  {t(`cc.cat.${c.key}`)} <span className={`count ${n ? "has" : ""}`}>{n}</span>
                </strong>
                <span className="hint">{checkNote(c.key, st, t)}</span>
              </span>
            </button>
          );
        })}
      </div>

      <div className="report-filters">
        <span className="filter-status" role="status">
          {t("cc.showing", { n: visible.length, total: issues.length })}
        </span>
        {filtered && (
          <button
            type="button"
            className="link small"
            onClick={() => {
              setCategory("all");
              setSeverity("all");
            }}
          >
            {t("cc.clear")}
          </button>
        )}
      </div>

      <div className="columns">
        <div className="left-pane">
          {check.text && (
            <div className="card text-pane">
              <div className="pane-head">
                <h3>{t("rep.text")}</h3>
              </div>
              <HighlightedText text={check.text} issues={issues} active={active} visibleIds={visibleIds} onPick={pickFromText} />
              <div className="legend">
                {SEVERITIES.map((s) => (
                  <span key={s}>
                    <span className={`dot ${SEVERITY_COLOR[s]}`} /> {t(`cc.sev.${s}`)}
                  </span>
                ))}
              </div>
            </div>
          )}
          {report.images.length > 0 && (
            <div className="card">
              <h3>{t("cc.images", { n: report.images.length })}</h3>
              <ul className="thumb-grid">
                {report.images.map((im) => (
                  <li key={im.id} className={`thumb ${flaggedImages.has(im.id) ? "flagged" : ""}`}>
                    <img src={im.thumb} alt={im.name} />
                    <span className="thumb-name" title={im.name}>
                      {im.name}
                    </span>
                    <span className="thumb-src">{tx(im.source)}</span>
                    {flaggedImages.has(im.id) && <span className="thumb-flag">{t("cc.flagged")}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div className="detail-pane">
          {visible.length === 0 ? (
            <div className="card all-clear">
              <div className="all-clear-icon">✓</div>
              <h3>{issues.length ? t("cc.noneInFilter") : t("cc.noneFound")}</h3>
              <p className="hint">{t("cc.noneCaveat")}</p>
            </div>
          ) : (
            <ul className="cc-issues">
              {visible.map((issue) => (
                <IssueCard key={issue.id} issue={issue} active={active === issue.id} onPick={() => pickIssue(issue.id)} imagesById={imagesById} />
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

function HighlightedText({ text, issues, active, visibleIds, onPick }) {
  const { t } = useI18n();
  const marks = issues
    .filter((i) => i.start != null && i.end > i.start)
    .sort((a, b) => a.start - b.start || SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]);
  const pieces = [];
  let cursor = 0;
  for (const m of marks) {
    if (m.start < cursor) continue; // 和前一处重叠时只标一处，问题仍在右侧列表里
    if (m.start > cursor) pieces.push(<span key={`t${cursor}`}>{text.slice(cursor, m.start)}</span>);
    pieces.push(
      <mark
        key={m.id}
        id={`span-${m.id}`}
        className={`cc-mark ${SEVERITY_COLOR[m.severity]} ${active === m.id ? "active" : ""} ${visibleIds.has(m.id) ? "" : "filtered-out"}`}
        role="button"
        tabIndex={0}
        title={t(`cc.sev.${m.severity}`)}
        onClick={() => onPick(m.id)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onPick(m.id);
          }
        }}
      >
        {text.slice(m.start, m.end)}
      </mark>,
    );
    cursor = m.end;
  }
  if (cursor < text.length) pieces.push(<span key="tail">{text.slice(cursor)}</span>);
  return <div className="annotated cc-text">{pieces}</div>;
}

function IssueCard({ issue, active, onPick, imagesById }) {
  const { t, tx } = useI18n();
  const color = SEVERITY_COLOR[issue.severity];
  const ev = issue.evidence || {};
  const cat = CATEGORIES.find((c) => c.key === issue.category);
  return (
    <li
      id={`issue-${issue.id}`}
      className={`card cc-issue ${color} ${active ? "active" : ""}`}
      onClick={onPick}
      onKeyDown={(e) => {
        if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onPick();
        }
      }}
      tabIndex={0}
      aria-current={active ? "true" : undefined}
    >
      <div className="cc-issue-head">
        <span className={`tag ${color}`}>{t(`cc.sev.${issue.severity}`)}</span>
        <span className="tag">
          {cat?.icon} {t(`cc.cat.${issue.category}`)}
        </span>
        {issue.page && <span className="page-badge">{t("cc.page", { n: issue.page })}</span>}
      </div>
      <h3 className="cc-issue-title">{tx(issue.title)}</h3>
      {issue.quote && <blockquote className="evidence-quote">{issue.quote}</blockquote>}
      {ev.other?.quote && (
        <>
          <div className="hint">{t("cc.otherPlace")}</div>
          <blockquote className="evidence-quote">{ev.other.quote}</blockquote>
        </>
      )}
      <p className="explain">{tx(issue.detail)}</p>
      {ev.reported && ev.recomputed && (
        <div className="cc-compare">
          <span>
            {t("cc.reported")} <b>{ev.reported}</b>
          </span>
          <span>
            {t("cc.recomputed")} <b className="bad">{ev.test ? `p ≈ ${ev.recomputed}` : ev.recomputed}</b>
          </span>
        </div>
      )}
      {ev.doi && (
        <div className="cc-doi">
          <a href={ev.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
            doi:{ev.doi}
          </a>
          {ev.title && <span className="muted"> · {ev.title}</span>}
        </div>
      )}
      {issue.image_ids?.length > 0 && (
        <div className="cc-issue-images">
          {issue.image_ids.map(
            (iid) =>
              imagesById[iid] && (
                <figure key={iid}>
                  <img src={imagesById[iid].thumb} alt={imagesById[iid].name} />
                  <figcaption title={imagesById[iid].name}>
                    {imagesById[iid].name} · {tx(imagesById[iid].source)}
                  </figcaption>
                </figure>
              ),
          )}
        </div>
      )}
      {ev.confidence != null && <div className="hint">{t("cc.confidence", { n: Math.round(ev.confidence * 100) })}</div>}
    </li>
  );
}

function Progress({ check }) {
  const { t, tx } = useI18n();
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 500);
    return () => clearInterval(timer);
  }, []);
  const current = Math.max(0, check.stages.findIndex((s) => s.key === check.stage));
  const pct = check.status === "queued" ? 4 : Math.round(((current + 0.5) / check.stages.length) * 100);
  return (
    <div className="card progress">
      <h2>{t("cc.progTitle")}</h2>
      <div className="bar" role="progressbar" aria-label={t("cc.progTitle")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="bar-fill" style={{ width: `${pct}%` }} />
      </div>
      <ol className="stages">
        {check.stages.map((s, i) => (
          <li
            key={s.key}
            className={i < current ? "done" : i === current && check.status !== "queued" ? "current" : ""}
            aria-current={i === current && check.status !== "queued" ? "step" : undefined}
          >
            <span className="stage-dot">{i < current ? "✓" : i + 1}</span>
            <div>
              <div>{tx(s.label)}</div>
              <div className="hint">{t(`cc.prog.${s.key}`)}</div>
            </div>
          </li>
        ))}
      </ol>
      <p className="hint center">{t("cc.progElapsed", { s: elapsed })}</p>
    </div>
  );
}
