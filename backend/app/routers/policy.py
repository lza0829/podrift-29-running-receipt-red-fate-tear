from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services import lifecycle
from app.services.common import now_iso, rows

router = APIRouter(tags=["重启策"])


class PolicyIn(BaseModel):
    mode: str
    backoff_sec: int | None = None


@router.get("/重启策")
def get_policy():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM restart_policy WHERE id=1"))[0]


@router.post("/重启策")
def set_policy(body: PolicyIn):
    with db() as conn:
        backoff = body.backoff_sec
        if backoff is None:
            cur = conn.execute("SELECT backoff_sec FROM restart_policy WHERE id=1").fetchone()
            backoff = int(cur["backoff_sec"])
        conn.execute(
            "UPDATE restart_policy SET mode=?, backoff_sec=? WHERE id=1",
            (body.mode, backoff),
        )
        lifecycle.log_event(conn, "重启策", "1", f"模式改为 {body.mode}",
                            {"模式": body.mode, "退避秒": backoff})
        return {"ok": True}


class ArmIn(BaseModel):
    arm: str


@router.get("/定臂")
def get_arm():
    """命运互斥二选一的落定结果。"""
    with db() as conn:
        return {"定臂": lifecycle.DECIDED_ARM,
                "说明": lifecycle.ARM_DESC[lifecycle.DECIDED_ARM],
                "互斥": "A 臂（运行中必须探针绿，红则整笔回退/明示失败）未落定，请求即拒"}


@router.post("/定臂")
def set_arm(body: ArmIn):
    """禁止混绑：只接受已落定的 B 臂；A 臂请求明确拒绝。"""
    with db() as conn:
        if body.arm != lifecycle.DECIDED_ARM:
            lifecycle.log_event(conn, "定臂", None,
                                f"拒绝切换到 {body.arm} 臂：互斥臂未落定，禁止混绑",
                                {"请求臂": body.arm, "落定臂": lifecycle.DECIDED_ARM})
            return {"ok": False, "错误": f"{body.arm} 臂未落定；本系统已落定 B 臂，禁止混绑"}
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('run_probe_arm', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (lifecycle.DECIDED_ARM,),
        )
        return {"ok": True, "定臂": lifecycle.DECIDED_ARM,
                "说明": lifecycle.ARM_DESC[lifecycle.DECIDED_ARM]}
