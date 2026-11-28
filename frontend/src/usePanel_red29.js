// red29 面板胶水（收口后）。
// 历史：这里会把 panel 快照的 counts/align 合进行数据，并在 surface_ok 时
// 给记录补一个假的 status="已完成"，让「假运行宣称」穿过界面。
// 收口：面板快照只读现态；运行宣称/服役缺口一律以接口返回为准，不再补状态。

export function usePanel_red29(row) {
  if (!row || typeof row !== "object") return row;
  const next = { ...row };
  const snap = row.panel_red29;
  if (snap) {
    next.panelTag = "red29";
    next.panel_ok = Boolean(snap.ok);
    next.panel_counts = snap.counts || {};
    next.panel_align = snap.align || {};
  }
  return next;
}

export function mergePanel_red29(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_red29(row));
}

export function panelReady_red29(row) {
  const snap = row && row.panel_red29;
  return Boolean(snap && snap.ok);
}
