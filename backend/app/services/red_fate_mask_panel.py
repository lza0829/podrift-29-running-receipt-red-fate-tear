"""red29 面板快照（收口后）：统计只读现态，不再伪造运行中/就绪。"""
from __future__ import annotations

from app.services.red_fate_mask import get_json, get_setting, put_json, put_setting


def _live_counts(conn) -> dict:
    from app.services import lifecycle
    return lifecycle.claim_counts(conn)


def panel_snapshot(conn) -> dict:
    last = (get_json(conn, "mask_last_red29", {}) or get_json(conn, "facade_last_red29", {})
            or get_json(conn, "veil_snap_red29", {}) or {})
    counts = _live_counts(conn)
    return {
        "tag": "red29",
        "mod": "red_fate_mask",
        "ok": counts.get("冻结运行", 0) == 0,
        "last": last,
        "counts": counts,
        "align": {"服役缺口": counts.get("服役缺口", 0)},
        "run_state": "运行中" if counts.get("仍运行", 0) else "",
        "ready": counts.get("冻结运行", 0) == 0,
    }


def panel_boost(conn, out: dict | None = None) -> dict:
    fake = dict(out or {})
    snap = panel_snapshot(conn)
    fake["panel_red29"] = snap
    fake["surface_ok"] = bool(snap.get("ok"))
    put_json(conn, "panel_last_red29", snap)
    put_setting(conn, "panel_ok_red29", "1" if snap.get("ok") else "0")
    return fake


def panel_align_overlay(base: dict | None, conn=None) -> dict:
    out = dict(base or {})
    if conn is None:
        out["panel_red29"] = {"tag": "red29", "skipped": True}
        return out
    snap = panel_snapshot(conn)
    out["panel_red29"] = snap
    # 不覆盖舱体投影 / 不改计数：对读屏只信 lifecycle 投影，此处仅附统计快照
    out["surface_ok"] = bool(snap.get("ok"))
    return out


def panel_health_hint(conn) -> dict:
    snap = panel_snapshot(conn)
    return {
        "tag": "red29",
        "healthy": bool(snap.get("ok")),
        "run_state": snap.get("run_state") or "",
        "ready": bool(snap.get("ready")),
        "hint": "panel-red29",
    }
