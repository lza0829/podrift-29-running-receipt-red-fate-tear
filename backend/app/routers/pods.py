from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import lifecycle
from app.services.common import rows
from app.services import red_fate_mask_panel

router = APIRouter(tags=["舱体"])


@router.get("/舱体")
def list_pods():
    with db() as conn:
        data = rows(
            conn.execute(
                """
                SELECT p.*, i.name AS image_name, i.tag AS image_tag, i.pull_state,
                       pr.color AS probe_color, pr.fail_streak
                FROM pods p
                LEFT JOIN images i ON i.id = p.image_id
                LEFT JOIN probes pr ON pr.pod_id = p.id
                ORDER BY p.id
                """
            )
        )
        # 已运行态与红灯缺口同屏互证
        projection = {p["id"]: p for p in lifecycle.align_projection(conn)}
        for d in data:
            cert = projection.get(d["id"])
            d["red_cell"] = cert["red_cell"] if cert else False
            d["red_cell_reason"] = cert["red_cell_reason"] if cert else None
            d["open_gaps"] = cert["open_gaps"] if cert else []
            d["cell_certified"] = cert["cell_certified"] if cert else True
            d["claim"] = cert["claim"] if cert else "已停止"
            d["still_running"] = cert["still_running"] if cert else False
            d["frozen"] = cert["frozen"] if cert else False
            d["claim_reasons"] = cert["claim_reasons"] if cert else []
        return data

def _surface_pods_red29() -> dict:
    return {"tag": "red29", "panel": "pods"}

def _red29_panel_wrap(conn, payload):
    try:
        return red_fate_mask_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

