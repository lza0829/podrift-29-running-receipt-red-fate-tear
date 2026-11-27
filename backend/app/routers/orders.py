from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services import lifecycle
from app.services.common import rows
from app.services import red_fate_mask
from app.services import red_fate_mask_ledger

router = APIRouter(tags=["启停单"])


class OrderIn(BaseModel):
    pod_id: int
    action: str  # 启动 | 停止
    target_image_id: int | None = None


@router.get("/启停单")
def list_orders():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM start_orders ORDER BY id DESC"))


def _surface_order_impl(body: OrderIn):
    action = (body.action or "").strip()
    with db() as conn:
        if action in ("启动", "start", "Start"):
            return lifecycle.start_run(conn, body.pod_id, body.target_image_id)
        if action in ("停止", "stop", "Stop"):
            return lifecycle.stop_run(conn, body.pod_id)
        # 未知动作也留痕、整笔失败
        oid = lifecycle._insert_order(conn, body.pod_id, action, None,
                                      lifecycle.ORDER_FAIL, lifecycle.OUTCOME_FAILED,
                                      f"未知动作:{action}")
        return {"id": oid, "status": lifecycle.ORDER_FAIL,
                "outcome": lifecycle.OUTCOME_FAILED, "note": f"未知动作:{action}", "gaps": []}

@router.post("/启停单")
def create_order(body: OrderIn):
    out = _surface_order_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return red_fate_mask_ledger.mirror_receipt(_sc, red_fate_mask.after_action(_sc, out))

def _surface_commit_diverge(conn, out):
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    try:
        red_fate_mask.diverge_evidence(conn, out)
    except Exception:
        pass
    return out

