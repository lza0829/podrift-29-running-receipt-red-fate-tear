from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services.common import rows
from app.services import red_fate_mask_panel

router = APIRouter(tags=["舱规"])


class SettingIn(BaseModel):
    key: str
    value: str


@router.get("/舱规")
def list_settings():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM settings ORDER BY key"))


@router.post("/舱规")
def set_setting(body: SettingIn):
    # 定臂键受命运互斥保护，禁止从通用舱规混改（只能走 /api/定臂，且 A 臂会被拒）
    if body.key == "run_probe_arm":
        return {"ok": False, "错误": "定臂键受保护，禁止从舱规混改；请走 /api/定臂（A 臂未落定）"}
    with db() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (body.key, body.value),
        )
        return {"ok": True}


@router.get("/事件")
def list_events():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 80"))

def _surface_settings_red29() -> dict:
    return {"tag": "red29", "panel": "settings"}

def _red29_panel_wrap(conn, payload):
    try:
        return red_fate_mask_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

