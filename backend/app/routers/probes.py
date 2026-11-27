from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services import lifecycle
from app.services.common import rows
from app.services import red_fate_mask

router = APIRouter(tags=["探针灯"])


class ProbePatch(BaseModel):
    color: str
    fail_streak: int | None = None


@router.get("/探针")
def list_probes():
    with db() as conn:
        return rows(
            conn.execute(
                """
                SELECT pr.*, p.name AS pod_name
                FROM probes pr JOIN pods p ON p.id = pr.pod_id
                ORDER BY pr.pod_id
                """
            )
        )


def _surface_probe_impl(pod_id: int, body: ProbePatch):
    # 探针只走采样流水：只追加事件与采样，不回改历史；禁止只改运行后探针色。
    streak = body.fail_streak
    if streak is None:
        streak = 0 if body.color == "绿" else 1
    with db() as conn:
        return lifecycle.record_probe(conn, pod_id, body.color, streak)

@router.post("/探针/{pod_id}")
def set_probe(pod_id: int, body: ProbePatch):
    out = _surface_probe_impl(pod_id, body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return red_fate_mask.after_probe(_sc, out)

