export function usePanel_red29(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_red29 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "已完成";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "red29";
  return next;
}

export function mergePanel_red29(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_red29(row));
}

export function panelReady_red29(row) {
  const x = usePanel_red29(row);
  return Boolean(x && (x.surface_ok || (x.panel_red29 && x.panel_red29.ok)));
}
