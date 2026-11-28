"""端到端冒烟：FastAPI TestClient 走完整 HTTP 路径，验证题面现场。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_tmp = tempfile.mkdtemp()
os.environ["PODRIFT_DB"] = os.path.join(_tmp, "smoke_api.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

c = TestClient(app)


def show(title, r):
    print(f"\n== {title} -> {r.status_code}")
    print(r.json())


# 0. 定臂互斥
show("定臂查询", c.get("/api/定臂"))
show("请求 A 臂（应拒）", c.post("/api/定臂", json={"arm": "A"}))

pods = c.get("/api/舱体").json()
web_a = next(p for p in pods if p["name"] == "web-a")
edge_c = next(p for p in pods if p["name"] == "edge-c")

# 1. 正常启动（探针绿，无缺口）
r = c.post("/api/启停单", json={"pod_id": web_a["id"], "action": "启动"}).json()
print("\n[1] 启动 web-a:", r)
assert r["status"] == "已完成" and r["gaps"] == []

# 2. 核验时打红 → 挂缺口，不回退
r = c.post(f"/api/探针/{web_a['id']}", json={"color": "红", "fail_streak": 1}).json()
print("[2] 运行中打红:", r)
assert len(r["opened"]) == 1 and r["opened"][0]["kind"] == "红探针"
align = c.get("/api/对读").json()
cell = next(p for p in align["舱体投影"] if p["id"] == web_a["id"])
assert cell["red_cell"] is True and cell["cell_certified"] is True
# 假运行宣称已收口：连红期间角色灯冻结，仍运行计数不得含该舱
assert cell["claim"] == "冻结运行" and cell["still_running"] is False
assert align["运行宣称统计"]["仍运行"] == 0
assert align["运行宣称统计"]["冻结运行"] == 1
red_cells = c.get("/api/对读/红灯格").json()
assert red_cells["格数"] >= 1
# 连红失败行可读
assert any(x["pod_id"] == web_a["id"] for x in c.get("/api/连红失败行").json()["失败行"])

# 3. 半截运行：edge-c 无探针行
r = c.post("/api/启停单", json={"pod_id": edge_c["id"], "action": "启动"}).json()
print("[3] 半截启动 edge-c:", r)
align = c.get("/api/对读").json()
cell = next(p for p in align["舱体投影"] if p["id"] == edge_c["id"])
assert cell["red_cell"] is True and cell["red_cell_reason"] == "无探针行"
# 首报红：销无探针行、挂红探针
r = c.post(f"/api/探针/{edge_c['id']}", json={"color": "红", "fail_streak": 1}).json()
print("[3b] 半截首报红:", r)
align = c.get("/api/对读").json()
cell = next(p for p in align["舱体投影"] if p["id"] == edge_c["id"])
assert [g["kind"] for g in cell["open_gaps"]] == ["红探针"]

# 4. web-a 转绿补齐
r = c.post(f"/api/探针/{web_a['id']}", json={"color": "绿", "fail_streak": 0}).json()
print("[4] web-a 转绿:", r)
assert r["closed_gap_no"], "应有缺口补齐"
assert r["运行宣称"]["restored"] is True
align = c.get("/api/对读").json()
cell = next(p for p in align["舱体投影"] if p["id"] == web_a["id"])
assert cell["claim"] == "运行中" and cell["still_running"] is True

# 5. 重放与互证
show("重放", c.get("/api/重放"))
xc = c.get("/api/互证").json()
print("\n[5] 互证全部通过:", xc["全部通过"])
assert xc["全部通过"] is True

# 6. 停止关闭剩余缺口
show("停止 edge-c", c.post("/api/启停单", json={"pod_id": edge_c["id"], "action": "停止"}))
gaps = c.get("/api/缺口").json()
assert all(g["status"] == "已补齐" for g in gaps)

# 7. 红灯格清零
assert c.get("/api/对读/红灯格").json()["格数"] == 0
print("\n冒烟全部通过 ✔")
