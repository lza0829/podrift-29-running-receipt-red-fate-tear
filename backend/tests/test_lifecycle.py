"""
B 臂夹具测试（pytest）
覆盖题面四夹具：
  1. 运行中打红 → 挂缺口（不回退、不默默当绿），转绿补齐，结局可重放
  2. 运行中挂红灯缺口 → 启停单/对读屏红灯格/台账三处互证
  3. 半截运行（无探针行）→ 无探针行缺口；首报红销旧挂新；停止关闭
  4. 并发翻转 → 唯一偏索引兜底不重挂；红/绿并发最终态确定
另含：定臂互斥（A 臂拒绝）、配额不足失败、重复启动驳回。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import connect, init_schema  # noqa: E402
from app.services import lifecycle  # noqa: E402
from app.services.common import now_iso  # noqa: E402


def fresh_db(tmp_path: Path):
    # db.py 以 `from app.config import DB_PATH` 按值绑定，须直接改 app.db 的模块全局
    import app.db as dbmod
    db_file = tmp_path / "fixture.db"
    dbmod.DB_PATH = db_file
    conn = connect()
    init_schema(conn)
    conn.execute(
        "INSERT INTO images(name, tag, pull_state, layers_done, layers_total, ready_at) "
        "VALUES ('img','1','已就绪',4,4,?)", (now_iso(),),
    )
    conn.execute(
        "INSERT INTO quotas(id, cpu_used, cpu_limit, mem_used_mb, mem_limit_mb) "
        "VALUES (1, 0, 4, 0, 2048)",
    )
    conn.execute("INSERT INTO restart_policy(id, mode, backoff_sec) VALUES (1,'失败重启',5)")
    conn.execute("INSERT INTO settings(key,value) VALUES ('run_probe_arm','B')")
    conn.commit()
    conn.close()
    return db_file


def new_pod(conn, name: str, with_probe: bool, color: str | None = None,
            cpu: float = 0.5, mem: int = 256) -> int:
    cur = conn.execute(
        "INSERT INTO pods(name, image_id, run_state, cpu_quota, mem_quota_mb) "
        "VALUES (?,1,'已停止',?,?)", (name, cpu, mem),
    )
    pod_id = int(cur.lastrowid)
    if with_probe:
        conn.execute("INSERT INTO probes(pod_id, color, fail_streak, updated_at) VALUES (?,?,?,?)",
                     (pod_id, color, 0, now_iso()))
    conn.commit()
    return pod_id


# ---------------- 夹具 1：运行中打红 → 挂缺口，不回退；转绿补齐；可重放 ----------------

def test_running_then_red_opens_gap_without_rollback(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p1", True, "绿")

        res = lifecycle.start_run(conn, pod_id, None)
        assert res["status"] == lifecycle.ORDER_DONE
        assert res["outcome"] == lifecycle.OUTCOME_RUNNING
        assert res["gaps"] == []  # 启动时探针绿，无缺口

        pod = conn.execute("SELECT * FROM pods WHERE id=?", (pod_id,)).fetchone()
        assert pod["run_state"] == "运行中"  # 运行先成

        # 核验时：舱体已运行，再把探针打红
        red = lifecycle.record_probe(conn, pod_id, "红", 1)
        assert len(red["opened"]) == 1
        assert red["opened"][0]["kind"] == lifecycle.GAP_RED

        # 不回退：舱体仍运行中，启动单仍是已完成/运行成功
        pod = conn.execute("SELECT * FROM pods WHERE id=?", (pod_id,)).fetchone()
        assert pod["run_state"] == "运行中"
        order = conn.execute("SELECT * FROM start_orders WHERE id=?",
                             (res["id"],)).fetchone()
        assert order["status"] == "已完成" and order["outcome"] == "运行成功"

        # 红灯格点亮且有缺口支撑，绝不计为红灯运行成功
        proj = {p["id"]: p for p in lifecycle.align_projection(conn)}
        cell = proj[pod_id]
        assert cell["red_cell"] is True
        assert cell["red_cell_reason"] == lifecycle.GAP_RED
        assert cell["cell_certified"] is True
        assert len(cell["open_gaps"]) == 1

        # 探针转绿 → 缺口补齐，红灯格熄灭
        lifecycle.record_probe(conn, pod_id, "绿", 0)
        proj = {p["id"]: p for p in lifecycle.align_projection(conn)}
        assert proj[pod_id]["red_cell"] is False
        assert proj[pod_id]["open_gaps"] == []
        gap = conn.execute("SELECT * FROM run_gaps WHERE pod_id=?", (pod_id,)).fetchone()
        assert gap["status"] == lifecycle.GAP_CLOSED

        # 运行结局可重放：事件流重建结果与现态互证
        verdict = lifecycle.cross_check(conn)
        assert all(v["all_pass"] for v in verdict)


def test_red_cell_never_counted_as_red_run_success(tmp_path):
    """对读屏运行中红灯格不得计红灯运行成功：红灯格只由待补缺口支撑。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p1", True, "绿")
        lifecycle.start_run(conn, pod_id, None)
        lifecycle.record_probe(conn, pod_id, "红", 2)

        cells = lifecycle.align_projection(conn)
        red = next(c for c in cells if c["id"] == pod_id)
        assert red["red_cell"] is True
        # 运行单结局仍写运行成功，但红灯格独立挂缺口，不把红当绿
        order = conn.execute(
            "SELECT outcome FROM start_orders WHERE pod_id=? ORDER BY id DESC LIMIT 1",
            (pod_id,),
        ).fetchone()
        assert order["outcome"] == "运行成功"
        assert red["open_gaps"][0]["kind"] == "红探针"
        assert red["cell_certified"] is True


# ---------------- 夹具 2：缺口三处可核（启停单 / 红灯格 / 台账） ----------------

def test_gap_visible_in_order_cell_and_ledger(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p2", True, "绿")
        res = lifecycle.start_run(conn, pod_id, None)
        lifecycle.record_probe(conn, pod_id, "红", 1)

        # 台账
        gap = conn.execute(
            "SELECT * FROM run_gaps WHERE run_order_id=? AND status='待补'", (res["id"],)
        ).fetchone()
        assert gap is not None and gap["kind"] == "红探针"

        # 启停单侧：运行订单 id 与缺口 run_order_id 互引
        assert gap["run_order_id"] == res["id"]

        # 对读屏红灯格
        cell = next(c for c in lifecycle.align_projection(conn) if c["id"] == pod_id)
        assert cell["red_cell"] is True
        assert cell["open_gaps"][0]["gap_no"] == gap["gap_no"]

        # 事件流可核（挂出事件带 payload）
        ev = conn.execute(
            "SELECT payload FROM events WHERE kind='缺口挂出' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        import json
        payload = json.loads(ev["payload"])
        assert payload["运行订单"] == res["id"] and payload["类别"] == "红探针"


# ---------------- 夹具 3：半截运行（无探针行） ----------------

def test_half_run_without_probe_row(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p3", with_probe=False)  # 无探针行
        res = lifecycle.start_run(conn, pod_id, None)
        assert res["outcome"] == lifecycle.OUTCOME_RUNNING

        # 运行中无探针行 → 无探针行缺口，红灯格点亮
        cell = next(c for c in lifecycle.align_projection(conn) if c["id"] == pod_id)
        assert cell["red_cell"] is True
        assert cell["red_cell_reason"] == lifecycle.GAP_MISSING
        assert cell["open_gaps"][0]["kind"] == lifecycle.GAP_MISSING

        # 首报红：销无探针行缺口，挂红探针缺口（不并存）
        lifecycle.record_probe(conn, pod_id, "红", 1)
        cell = next(c for c in lifecycle.align_projection(conn) if c["id"] == pod_id)
        kinds = sorted(g["kind"] for g in cell["open_gaps"])
        assert kinds == ["红探针"]
        closed = conn.execute(
            "SELECT kind, status FROM run_gaps WHERE pod_id=? ORDER BY id", (pod_id,)
        ).fetchall()
        assert [r["status"] for r in closed] == ["已补齐", "待补"]

        # 停止：剩余待补缺口随停止关闭
        lifecycle.stop_run(conn, pod_id)
        cell = next(c for c in lifecycle.align_projection(conn) if c["id"] == pod_id)
        assert cell["red_cell"] is False and cell["open_gaps"] == []
        assert conn.execute(
            "SELECT COUNT(*) c FROM run_gaps WHERE pod_id=? AND status='待补'", (pod_id,)
        ).fetchone()["c"] == 0
        assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


# ---------------- 夹具 4：并发翻转 ----------------

def test_concurrent_red_flips_open_single_gap(tmp_path):
    fresh_db(tmp_path)
    for round_no in range(3):  # 三轮压测，放大竞争窗口
        with connect() as conn:
            pod_id = new_pod(conn, f"p4-{round_no}", True, "绿")
            order_id = lifecycle.start_run(conn, pod_id, None)["id"]

        errors = []

        def flip(streak: int):
            try:
                c = connect()
                lifecycle.record_probe(c, pod_id, "红", streak)
                c.commit()
                c.close()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=flip, args=(i,)) for i in range(1, 8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []

        with connect() as conn:
            # 同笔运行同类待补缺口唯一：并发打红只挂一个
            open_gaps = conn.execute(
                "SELECT * FROM run_gaps WHERE pod_id=? AND run_order_id=? AND status='待补'",
                (pod_id, order_id),
            ).fetchall()
            assert len(open_gaps) == 1
            assert open_gaps[0]["kind"] == lifecycle.GAP_RED
            # 无孤儿挂出事件：每个挂出事件都对应一行台账（保存点回滚了竞争失败者）
            open_events = conn.execute(
                "SELECT COUNT(*) c FROM events WHERE kind='缺口挂出' AND ref=?", (str(pod_id),)
            ).fetchone()["c"]
            ledger_rows = conn.execute(
                "SELECT COUNT(*) c FROM run_gaps WHERE pod_id=? AND kind='红探针'", (pod_id,)
            ).fetchone()["c"]
            assert open_events == ledger_rows
            # 每次翻转都留了采样（7 条），探针色为最后写入的红
            assert conn.execute(
                "SELECT COUNT(*) c FROM probe_samples WHERE pod_id=?", (pod_id,)
            ).fetchone()["c"] >= 7
            assert conn.execute(
                "SELECT color FROM probes WHERE pod_id=?", (pod_id,)
            ).fetchone()["color"] == "红"
            assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


def test_concurrent_red_green_race_settles(tmp_path):
    """红绿并发翻转：无论谁后到，最终态自洽——绿则无缺口，红则恰一个红缺口。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p5", True, "绿")
        lifecycle.start_run(conn, pod_id, None)

    barrier = threading.Barrier(2)

    def red():
        c = connect()
        barrier.wait()
        lifecycle.record_probe(c, pod_id, "红", 1)
        c.commit(); c.close()

    def green():
        c = connect()
        barrier.wait()
        lifecycle.record_probe(c, pod_id, "绿", 0)
        c.commit(); c.close()

    t1, t2 = threading.Thread(target=red), threading.Thread(target=green)
    t1.start(); t2.start(); t1.join(); t2.join()

    with connect() as conn:
        color = conn.execute("SELECT color FROM probes WHERE pod_id=?", (pod_id,)).fetchone()["color"]
        cell = next(c for c in lifecycle.align_projection(conn) if c["id"] == pod_id)
        if color == "绿":
            assert cell["red_cell"] is False and cell["open_gaps"] == []
        else:
            assert cell["red_cell"] is True
            assert [g["kind"] for g in cell["open_gaps"]] == ["红探针"]
        assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


# ---------------- 互斥与失败路径 ----------------

def test_arm_a_rejected_no_mixing(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        conn.execute("UPDATE settings SET value='A' WHERE key='run_probe_arm'")
        conn.commit()
        pod_id = new_pod(conn, "p6", True, "绿")
        with pytest.raises(lifecycle.ArmNotChosen):
            lifecycle.start_run(conn, pod_id, None)
        with pytest.raises(lifecycle.ArmNotChosen):
            lifecycle.record_probe(conn, pod_id, "红", 1)
        # 被拒后无任何状态翻转
        assert conn.execute("SELECT run_state FROM pods WHERE id=?", (pod_id,)).fetchone()["run_state"] == "已停止"


def test_quota_failure_leaves_nothing(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p7", True, "绿", cpu=5.0, mem=4096)
        res = lifecycle.start_run(conn, pod_id, None)
        assert res["status"] == "失败" and res["outcome"] == "失败"
        assert conn.execute("SELECT run_state FROM pods WHERE id=?", (pod_id,)).fetchone()["run_state"] == "已停止"
        q = conn.execute("SELECT * FROM quotas WHERE id=1").fetchone()
        assert q["cpu_used"] == 0 and q["mem_used_mb"] == 0


def test_duplicate_start_rejected_while_running(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "p8", True, "绿")
        first = lifecycle.start_run(conn, pod_id, None)
        second = lifecycle.start_run(conn, pod_id, None)
        assert second["status"] == "失败"
        # 配额只占一次
        assert conn.execute("SELECT cpu_used FROM quotas WHERE id=1").fetchone()["cpu_used"] == 0.5


def test_replay_matches_live_through_full_cycle(tmp_path):
    fresh_db(tmp_path)
    with connect() as conn:
        a = new_pod(conn, "a", True, "绿")
        b = new_pod(conn, "b", with_probe=False)
        lifecycle.start_run(conn, a, None)
        lifecycle.start_run(conn, b, None)
        lifecycle.record_probe(conn, a, "红", 1)
        lifecycle.record_probe(conn, b, "红", 1)  # 半截舱首报红
        lifecycle.record_probe(conn, a, "绿", 0)
        replay = lifecycle.replay(conn)
        # a：红过又绿 → 无待补；b：红 → 一个红探针缺口
        assert replay[a]["run_state"] == "运行中" and replay[a]["open_kinds"] == []
        assert replay[b]["run_state"] == "运行中" and replay[b]["open_kinds"] == ["红探针"]
        assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


# ---------------- 假运行宣称收口（本轮四现场） ----------------

def test_claim_running_only_after_gap_cleared(tmp_path):
    """运行中连红 → 角色灯冻结（不计仍运行）；转绿补齐 → 恢复可核仍运行。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "c1", True, "绿")
        lifecycle.start_run(conn, pod_id, None)
        assert lifecycle.claim_counts(conn)["仍运行"] == 1

        lifecycle.record_probe(conn, pod_id, "红", 1)
        counts = lifecycle.claim_counts(conn)
        assert counts["仍运行"] == 0 and counts["冻结运行"] == 1 and counts["服役缺口"] == 1
        frozen_ev = conn.execute(
            "SELECT * FROM events WHERE kind='运行宣称冻结' AND ref=?", (str(pod_id),)
        ).fetchall()
        assert len(frozen_ev) == 1

        lifecycle.record_probe(conn, pod_id, "绿", 0)
        counts = lifecycle.claim_counts(conn)
        assert counts["仍运行"] == 1 and counts["冻结运行"] == 0 and counts["服役缺口"] == 0
        restored = conn.execute(
            "SELECT * FROM events WHERE kind='运行宣称恢复' AND ref=?", (str(pod_id),)
        ).fetchall()
        assert len(restored) == 1
        assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


def test_running_without_order_is_reclaimed_with_trace(tmp_path):
    """假运行宣称（无运行订单可核）：开机收口回收为已停止，且必留痕。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "c2", True, "红")
        conn.execute("UPDATE pods SET run_state='运行中', current_order_id=NULL WHERE id=?",
                     (pod_id,))
        conn.commit()

        # 读路径不得因对账而改态
        proj = {p["id"]: p for p in lifecycle.align_projection(conn)}
        assert proj[pod_id]["claim"] == lifecycle.CLAIM_FROZEN
        assert conn.execute("SELECT run_state FROM pods WHERE id=?", (pod_id,)
                            ).fetchone()["run_state"] == "运行中"

        out = lifecycle.startup_reconcile(conn)
        assert any(r["pod_id"] == pod_id for r in out["回收"])
        assert conn.execute("SELECT run_state FROM pods WHERE id=?", (pod_id,)
                            ).fetchone()["run_state"] == "已停止"
        assert conn.execute(
            "SELECT COUNT(*) c FROM events WHERE kind='运行宣称回收' AND ref=?",
            (str(pod_id),),
        ).fetchone()["c"] == 1


def test_startup_reconcile_backfills_gap_for_red_running(tmp_path):
    """运行中连红无缺口（旧库残留）：收口补挂红探针缺口并冻结宣称。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "c3", True, "绿")
        res = lifecycle.start_run(conn, pod_id, None)
        conn.execute("UPDATE probes SET color='红' WHERE pod_id=?", (pod_id,))
        conn.commit()
        assert conn.execute(
            "SELECT COUNT(*) c FROM run_gaps WHERE pod_id=? AND status='待补'", (pod_id,)
        ).fetchone()["c"] == 0

        out = lifecycle.startup_reconcile(conn)
        assert any(r["pod_id"] == pod_id and r["opened"] for r in out["对账"])
        gaps = conn.execute(
            "SELECT * FROM run_gaps WHERE pod_id=? AND run_order_id=? AND status='待补'",
            (pod_id, res["id"]),
        ).fetchall()
        assert [g["kind"] for g in gaps] == [lifecycle.GAP_RED]
        counts = lifecycle.claim_counts(conn)
        assert counts["仍运行"] == 0 and counts["冻结运行"] == 1


def test_probe_red_and_image_switch_interleave_settle(tmp_path):
    """打红与切镜像交错：写口串行化后最终态自洽，运行宣称可重放。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "c4", True, "绿")
        lifecycle.start_run(conn, pod_id, None)
        conn.execute(
            "INSERT INTO images(name, tag, pull_state, layers_done, layers_total) "
            "VALUES ('img2','2','拉取中',1,2)"
        )
        conn.commit()

    def red():
        c = connect()
        lifecycle.record_probe(c, pod_id, "红", 1)
        c.commit(); c.close()

    def pull():
        from app.services.common import begin_write
        c = connect()
        begin_write(c)
        c.execute("UPDATE images SET layers_done=2, pull_state='已就绪' WHERE id=2")
        c.commit(); c.close()

    threads = [threading.Thread(target=red), threading.Thread(target=pull),
               threading.Thread(target=red), threading.Thread(target=pull)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with connect() as conn:
        # 镜像推进到就绪，且不因交错把舱体运行态/探针色写乱
        img = conn.execute("SELECT pull_state FROM images WHERE id=2").fetchone()
        assert img["pull_state"] == "已就绪"
        pod = conn.execute("SELECT run_state FROM pods WHERE id=?", (pod_id,)).fetchone()
        assert pod["run_state"] == "运行中"
        probe = conn.execute("SELECT color FROM probes WHERE pod_id=?", (pod_id,)).fetchone()
        assert probe["color"] == "红"
        counts = lifecycle.claim_counts(conn)
        assert counts["冻结运行"] == 1 and counts["服役缺口"] == 1
        assert all(v["all_pass"] for v in lifecycle.cross_check(conn))


def test_audit_never_says_red_success(tmp_path):
    """审计：打红后运行宣称不得仍记「仍运行」；失败行可对读。"""
    fresh_db(tmp_path)
    with connect() as conn:
        pod_id = new_pod(conn, "c5", True, "绿")
        lifecycle.start_run(conn, pod_id, None)
        lifecycle.record_probe(conn, pod_id, "红", 3)
        verdict = {v["pod_id"]: v for v in lifecycle.cross_check(conn)}
        v = verdict[pod_id]
        assert v["frozen"] is True and v["still_running"] is False
        assert any(r["来源"] == "探针采样" for r in v["failure_rows"])
        assert v["claim"] == v["replay_claim"]
