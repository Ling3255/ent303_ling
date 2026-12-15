import { NavLink } from "react-router-dom";
import { useI18n } from "../i18n.jsx";

// 首页顶部的两个功能入口：引用核查 / 正确性检测
export default function ModuleTabs() {
  const { t } = useI18n();
  const items = [
    { to: "/", end: true, icon: "❝", key: "cite" },
    { to: "/correctness", end: true, icon: "✓", key: "correct" },
  ];
  return (
    <nav className="module-tabs" aria-label={t("mod.label")}>
      {items.map((m) => (
        <NavLink key={m.to} to={m.to} end={m.end} className="module-tab">
          <span className="module-icon" aria-hidden="true">
            {m.icon}
          </span>
          <span className="module-body">
            <span className="module-title">
              {t(`mod.${m.key}.title`)}
              <em>{t(`mod.${m.key}.badge`)}</em>
            </span>
            <span className="module-text">{t(`mod.${m.key}.text`)}</span>
          </span>
        </NavLink>
      ))}
    </nav>
  );
}
