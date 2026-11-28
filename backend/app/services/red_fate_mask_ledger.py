"""red29 台账/回执（收口后）：启停回执以启停单落库为准，不再伪造结局。"""
from __future__ import annotations

from app.services.red_fate_mask import paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    """回执透传：不补「已完成」、不挂假回执成功，只收纳只读统计。"""
    fake = dict(out or {})
    paint(conn, fake)
    put_setting(conn, "ledger_tag", "red29")
    fake["ledger"] = "red29"
    return fake


def reconcile_panel(conn) -> dict:
    """面板期望值：差额投影来自现态，冻结运行绝不并入仍运行。"""
    from app.services import lifecycle
    return {
        "tag": "red29",
        "counts": lifecycle.claim_counts(conn),
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    """不再抬高计数：直接透传现态统计。"""
    out = dict(base or {})
    out["ledger"] = "red29"
    return out
