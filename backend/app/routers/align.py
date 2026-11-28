from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import lifecycle
from app.services.common import rows
from app.services import red_fate_mask
from app.services import red_fate_mask_panel

router = APIRouter(tags=["对读屏"])


def _surface_align_impl():
    with db() as conn:
        pods = lifecycle.align_projection(conn)
        quota = dict(conn.execute("SELECT * FROM quotas WHERE id=1").fetchone())
        policy = dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())
        arm = lifecycle.get_arm(conn)
        return {"定臂": arm, "定臂说明": lifecycle.ARM_DESC[arm],
                "运行宣称统计": lifecycle.claim_counts(conn),
                "舱体投影": pods, "配额": quota, "重启策": policy}


@router.get("/对读/红灯格")
def red_cells():
    """运行中红灯格：红探针或无探针行，且每格必须有待补缺口可核。"""
    with db() as conn:
        cells = [
            {
                "pod_id": p["id"], "name": p["name"],
                "run_state": p["run_state"],
                "claim": p["claim"],
                "still_running": p["still_running"],
                "probe_color": p["probe_color"],
                "red_cell_reason": p["red_cell_reason"],
                "open_gaps": p["open_gaps"],
                "cell_certified": p["cell_certified"],
            }
            for p in lifecycle.align_projection(conn) if p["red_cell"]
        ]
        return {"红灯格": cells, "格数": len(cells)}


@router.get("/缺口")
def list_gaps():
    with db() as conn:
        return rows(conn.execute(
            """
            SELECT g.*, p.name AS pod_name, o.status AS order_status, o.outcome AS order_outcome
            FROM run_gaps g
            JOIN pods p ON p.id = g.pod_id
            JOIN start_orders o ON o.id = g.run_order_id
            ORDER BY g.id
            """
        ))


@router.get("/连红失败行")
def failure_rows():
    """连红失败行：红采样 + 失败启停单，运行宣称须能与之对读。"""
    with db() as conn:
        pods = rows(conn.execute("SELECT id, name FROM pods ORDER BY id"))
        out = []
        for p in pods:
            fr = lifecycle.failure_rows(conn, p["id"])
            if fr:
                out.append({"pod_id": p["id"], "name": p["name"], "失败行": fr})
        return {"失败行": out}


@router.get("/重放")
def replay_view():
    """从事件流重放运行结局与运行宣称，与现态对读。"""
    with db() as conn:
        return {"定臂": lifecycle.get_arm(conn), "重放": lifecycle.replay(conn)}


@router.get("/互证")
def cross_check_view():
    """已运行态 / 运行后探针行 / 红灯格 / 运行宣称 多方互证结论。"""
    with db() as conn:
        verdict = lifecycle.cross_check(conn)
        return {"全部通过": all(v["all_pass"] for v in verdict), "明细": verdict}


@router.post("/收口")
def reconcile_now():
    """显式收口：为连红运行舱补挂缺口、冻结对不齐的运行宣称（留痕）。"""
    with db() as conn:
        return lifecycle.startup_reconcile(conn)


@router.get("/对读")
def align_view():
    out = _surface_align_impl()
    with db() as _sc:
        return red_fate_mask_panel.panel_align_overlay(red_fate_mask.overlay_overview(out, _sc), _sc)
