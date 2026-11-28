"""red29 回执/面板提示（收口后）：只读现态，不伪造成功回执。"""
from __future__ import annotations

from app.services.red_fate_mask import get_json, get_setting


def describe_surface(conn) -> dict:
    return {
        "ok": get_setting(conn, "surface_ok", "0") == "1",
        "last": get_json(conn, "surface_last", {}) or {},
        "tag": "red29",
    }


def merge_receipt(out: dict) -> dict:
    """回执透传：不再因 surface_ok 就把状态补成「已完成」/ 回执成功。"""
    return dict(out or {})


def panel_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "surface_ok": bool(last.get("ok")),
        "order_id": last.get("order_id"),
        "counts": dict(last.get("counts") or {}),
        "tag": "red29",
    }


def align_bucket_hint(last: dict | None = None) -> dict:
    last = last or {}
    counts = last.get("counts") or {}
    return {
        "已启动": int(counts.get("仍运行", 0)),
        "已冻结": int(counts.get("冻结运行", 0)),
        "服役缺口": int(counts.get("服役缺口", 0)),
        "tag": "red29",
    }
