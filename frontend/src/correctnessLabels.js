// 正确性检测的五个类别（顺序即界面顺序）和严重程度对应的颜色。
export const CATEGORIES = [
  { key: "consistency", icon: "≠" },
  { key: "stats", icon: "∑" },
  { key: "facts", icon: "!" },
  { key: "references", icon: "↺" },
  { key: "images", icon: "▣" },
];

export const SEVERITIES = ["high", "medium", "low"];
export const SEVERITY_COLOR = { high: "red", medium: "yellow", low: "blue" };
export const SEVERITY_RANK = { high: 0, medium: 1, low: 2 };

// 检查状态下面那行小字
export function checkNote(key, check, t) {
  const status = check?.status;
  if (status === "unavailable") return t("cc.note.unavailable");
  if (status === "failed") return t("cc.note.failed");
  if (key === "stats") return status === "done" ? t("cc.note.stats", { tests: check.tests, percents: check.percents }) : t("cc.note.statsEmpty");
  if (key === "references") return status === "done" ? t("cc.note.refs", { n: check.dois }) : t("cc.note.refsEmpty");
  if (key === "images") return status === "done" ? t("cc.note.images", { n: check.count }) : t("cc.note.imagesEmpty");
  return status === "done" ? t("cc.note.llm") : t("cc.note.empty");
}
