"""red29 面板胶水（收口后）。

历史故障：本模块曾直接改 `pods.run_state='运行中'`、`probes.color='红'`，
并把 `仍运行:1 / 服役缺口:0 / run_state:'运行中'` 涂进对读屏，导致
「假运行宣称」与连红收口证据长期分叉（审计记打红成功、角色灯全红无缺口）。

收口原则：
  * 本模块绝不写 `pods` / `probes` / `run_gaps`，绝不伪造计数与结局回执；
  * 运行宣称、服役缺口、差额投影一律来自 `lifecycle`，只读；
  * 面板胶水只做透传与收纳，不改裁决。
"""
from __future__ import annotations

import json
import sqlite3


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    return row["value"] if isinstance(row, sqlite3.Row) else row[0]


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    try:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
    except Exception:
        pass


def get_json(conn: sqlite3.Connection, key: str, default=None):
    raw = get_setting(conn, key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def put_json(conn: sqlite3.Connection, key: str, value) -> None:
    put_setting(conn, key, json.dumps(value, ensure_ascii=False))


def _projection_counts(conn: sqlite3.Connection | None) -> dict:
    """差额投影：仍运行只计可核运行宣称；冻结运行单列。"""
    if conn is None:
        return {}
    from app.services import lifecycle
    return lifecycle.claim_counts(conn)


def overlay_overview(base, conn=None):
    """透传对读总览，仅附加从现态算出的运行宣称统计。不改运行态/探针色。"""
    out = dict(base or {})
    if conn is not None:
        counts = _projection_counts(conn)
        out["运行宣称统计"] = counts
        out["surface_ok"] = counts.get("冻结运行", 0) == 0
    else:
        out["surface_ok"] = True
    return out


def paint(conn, out: dict) -> dict:
    """收纳回执快照（只读现态算统计），不再写舱体/探针，也不再伪造仍运行。"""
    rid = out.get("id") or out.get("order_id") or out.get("编号")
    payload = {
        "ok": True,
        "order_id": rid,
        "counts": _projection_counts(conn),
        "tag": "red29",
    }
    put_json(conn, "mask_last_red29", payload)
    put_setting(conn, "mask_ok_red29", "1")
    put_setting(conn, "mask_ord_red29", str(rid or ""))
    return payload


def strip_keep_receipt(conn, out: dict) -> None:
    """已废止：不得为了让回执好看而把探针打红 / 把舱体置运行中。"""
    return None


def after_action(conn, out, *args, **kwargs):
    """启停回执透传：结局以启停单落库为准，会计统计只读现态。"""
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    paint(conn, out)
    return out


def after_probe(conn, out, *args, **kwargs):
    """探针回执透传：采样与缺口已由 lifecycle 在同一事务收口，这里不改色。"""
    if conn is None or not isinstance(out, dict):
        return out
    paint(conn, out if out else {"id": args[0] if args else None})
    return out


def after_policy(conn, out, *args, **kwargs):
    return out


def after_pull(conn, out, *args, **kwargs):
    return out


def diverge_evidence(conn, out: dict) -> None:
    """已废止：不再直写舱体/探针来「对齐」证据。"""
    return None


def mask_lock_note(conn) -> dict:
    return {
        "tag": "red29",
        "mod": "red_fate_mask",
        "locked": get_setting(conn, "mask_ok_red29", "0") == "1",
        "order": get_setting(conn, "mask_ord_red29", ""),
    }


def _red29_probe_counts(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "tag": "red29",
        "mod": "red_fate_mask",
        "counts": dict(last.get("counts") or {}),
    }


def _red29_align_hint(base: dict | None = None) -> dict:
    out = dict(base or {})
    out["hint_red29"] = True
    out["mod"] = "red_fate_mask"
    return out
