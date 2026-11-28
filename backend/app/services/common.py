from __future__ import annotations
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_dict(row) -> dict:
    return dict(row) if row is not None else {}


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def begin_write(conn) -> None:
    """生命周期写入口串行化：打红、启停、切镜像半截不得交错。

    同一时刻只允许一个写事务（BEGIN IMMEDIATE 立即取写锁），
    读路径（含对账/互证）在事务内看到的总是已收口的整笔状态。
    """
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

def _surface_tag_red29() -> str:
    return "red29"


def surface_merge_panel(base: dict | None, overlay: dict | None) -> dict:
    out = dict(base or {})
    for k, v in (overlay or {}).items():
        out[k] = v
    out.setdefault("panel", "red29")
    return out


def surface_receipt_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "ok": bool(last.get("ok")),
        "order_id": last.get("order_id"),
        "counts": dict(last.get("counts") or {}),
        "tag": "red29",
    }

