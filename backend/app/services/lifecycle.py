"""
运行—探针生命周期（B 臂：允许运行中挂红灯缺口）

定臂（docs/定臂记录.md）：
  运行可先成，探针暂红；但红灯/无探针行必须落成可核缺口，
  缺口在启停单、对读屏运行中红灯格、run_gaps 台账三处互证，绝不默默当绿。

本模块是唯一裁决口：routers 不得自行改 run_state / probes / 配额。
所有状态翻转在同一事务内完成，并追加带 payload 的事件，保证结局可重放。
"""
from __future__ import annotations

import json
import sqlite3

from app.services.common import now_iso

# ---- 定臂：互斥二选一，只落 B；A 臂在 API 边界直接拒绝，禁止混绑 ----
DECIDED_ARM = "B"
ARM_DESC = {
    "B": "允许运行中挂红灯缺口：运行可先成，红灯/无探针行挂待补缺口，可核不默默当绿",
}

RUNNING = "运行中"
STOPPED = "已停止"
RED = "红"
GREEN = "绿"

ORDER_DONE = "已完成"
ORDER_FAIL = "失败"
OUTCOME_RUNNING = "运行成功"
OUTCOME_FAILED = "失败"
OUTCOME_STOPPED = "已停止"

GAP_RED = "红探针"
GAP_MISSING = "无探针行"
GAP_OPEN = "待补"
GAP_CLOSED = "已补齐"

CLOSE_GREEN = "探针转绿缺口补齐"
CLOSE_PROBE_ATTACHED = "探针行已补挂"
CLOSE_STOP = "停止关闭"


class ArmNotChosen(Exception):
    """请求了未落定的互斥臂（A 臂），拒绝执行，防止混绑。"""


def get_arm(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key='run_probe_arm'").fetchone()
    arm = row["value"] if row else DECIDED_ARM
    if arm != DECIDED_ARM:
        raise ArmNotChosen(
            f"当前定臂为 {DECIDED_ARM}（{ARM_DESC[DECIDED_ARM]}）；{arm} 臂未落定，禁止混绑"
        )
    return arm


def log_event(conn: sqlite3.Connection, kind: str, ref: str | None, detail: str,
              payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO events(kind, ref, detail, at, payload) VALUES (?,?,?,?,?)",
        (kind, ref, detail, now_iso(), json.dumps(payload, ensure_ascii=False) if payload else None),
    )
    return int(cur.lastrowid)


def _next_gap_no(conn: sqlite3.Connection, pod_id: int) -> int:
    row = conn.execute("SELECT COALESCE(MAX(gap_no),0)+1 AS n FROM run_gaps WHERE pod_id=?",
                       (pod_id,)).fetchone()
    return int(row["n"])


def _open_gap(conn: sqlite3.Connection, pod_id: int, order_id: int, kind: str,
              sample_id: int | None) -> dict | None:
    """挂出待补缺口。并发翻转时靠唯一偏索引兜底：已挂则不重挂。

    竞争失败时回滚到保存点，避免留下没有台账行的孤儿「缺口挂出」事件污染重放。
    """
    existing = conn.execute(
        "SELECT * FROM run_gaps WHERE pod_id=? AND run_order_id=? AND kind=? AND status=?",
        (pod_id, order_id, kind, GAP_OPEN),
    ).fetchone()
    if existing:
        return None
    gap_no = _next_gap_no(conn, pod_id)
    conn.execute("SAVEPOINT open_gap")
    try:
        event_id = log_event(
            conn, "缺口挂出", str(pod_id),
            f"舱 {pod_id} 订单 {order_id} 挂缺口：{kind}（缺口号 {gap_no}）",
            {"缺口号": gap_no, "舱": pod_id, "运行订单": order_id, "类别": kind,
             "采样": sample_id, "状态": GAP_OPEN},
        )
        cur = conn.execute(
            """
            INSERT INTO run_gaps(gap_no, pod_id, run_order_id, kind, opened_event_id,
                                 opened_sample_id, opened_at, status)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (gap_no, pod_id, order_id, kind, event_id, sample_id, now_iso(), GAP_OPEN),
        )
    except sqlite3.IntegrityError:
        # 并发翻转已抢先挂出同笔同类缺口：撤销本次尝试，事务内此前写入（采样等）保留
        conn.execute("ROLLBACK TO SAVEPOINT open_gap")
        conn.execute("RELEASE SAVEPOINT open_gap")
        return None
    conn.execute("RELEASE SAVEPOINT open_gap")
    return {"id": int(cur.lastrowid), "gap_no": gap_no, "kind": kind}


def _close_gap(conn: sqlite3.Connection, gap: sqlite3.Row, reason: str) -> None:
    event_id = log_event(
        conn, "缺口补齐", str(gap["pod_id"]),
        f"缺口号 {gap['gap_no']}（{gap['kind']}）补齐：{reason}",
        {"缺口号": gap["gap_no"], "舱": gap["pod_id"], "运行订单": gap["run_order_id"],
         "类别": gap["kind"], "原因": reason, "状态": GAP_CLOSED},
    )
    conn.execute(
        "UPDATE run_gaps SET status=?, closed_event_id=?, closed_at=? WHERE id=?",
        (GAP_CLOSED, event_id, now_iso(), gap["id"]),
    )


def _open_gaps(conn: sqlite3.Connection, pod_id: int, order_id: int) -> list[sqlite3.Row]:
    return list(conn.execute(
        "SELECT * FROM run_gaps WHERE pod_id=? AND run_order_id=? AND status=? ORDER BY id",
        (pod_id, order_id, GAP_OPEN),
    ).fetchall())


def _evaluate_running(conn: sqlite3.Connection, pod_id: int, order_id: int,
                      sample_id: int | None = None) -> list[dict]:
    """运行态探针对账：红→红探针缺口；无探针行→无探针行缺口。绝不改探针色。"""
    probe = conn.execute("SELECT * FROM probes WHERE pod_id=?", (pod_id,)).fetchone()
    opened: list[dict] = []
    if probe is None:
        g = _open_gap(conn, pod_id, order_id, GAP_MISSING, None)
        if g:
            opened.append(g)
    elif probe["color"] == RED:
        g = _open_gap(conn, pod_id, order_id, GAP_RED, sample_id)
        if g:
            opened.append(g)
    return opened


# ---------------- 启停 ----------------

def start_run(conn: sqlite3.Connection, pod_id: int, target_image_id: int | None) -> dict:
    get_arm(conn)
    pod = conn.execute("SELECT * FROM pods WHERE id=?", (pod_id,)).fetchone()
    if not pod:
        return {"错误": "舱体不存在"}

    img_id = target_image_id or pod["image_id"]
    if pod["run_state"] == RUNNING:
        order_id = _insert_order(conn, pod_id, "启动", img_id, ORDER_FAIL, OUTCOME_FAILED,
                                 "舱体已在运行中，重复启动整笔驳回")
        return {"id": order_id, "status": ORDER_FAIL, "outcome": OUTCOME_FAILED,
                "note": "舱体已在运行中，重复启动整笔驳回", "gaps": []}

    img = conn.execute("SELECT * FROM images WHERE id=?", (img_id,)).fetchone()
    if not img or img["pull_state"] != "已就绪":
        order_id = _insert_order(conn, pod_id, "启动", img_id, ORDER_FAIL, OUTCOME_FAILED,
                                 "镜像未就绪")
        return {"id": order_id, "status": ORDER_FAIL, "outcome": OUTCOME_FAILED,
                "note": "镜像未就绪", "gaps": []}

    q = conn.execute("SELECT * FROM quotas WHERE id=1").fetchone()
    need_cpu = float(pod["cpu_quota"])
    need_mem = int(pod["mem_quota_mb"])
    if (float(q["cpu_used"]) + need_cpu > float(q["cpu_limit"])
            or int(q["mem_used_mb"]) + need_mem > int(q["mem_limit_mb"])):
        order_id = _insert_order(conn, pod_id, "启动", img_id, ORDER_FAIL, OUTCOME_FAILED,
                                 "配额不足")
        return {"id": order_id, "status": ORDER_FAIL, "outcome": OUTCOME_FAILED,
                "note": "配额不足", "gaps": []}

    # 运行先成：舱体置运行中并占用配额
    order_id = _insert_order(conn, pod_id, "启动", img_id, ORDER_DONE, OUTCOME_RUNNING,
                             "启动成功（运行结局可重放）", commit_pod=False)
    conn.execute("UPDATE pods SET run_state=?, image_id=?, current_order_id=? WHERE id=?",
                 (RUNNING, img_id, order_id, pod_id))
    conn.execute(
        "UPDATE quotas SET cpu_used=cpu_used+?, mem_used_mb=mem_used_mb+? WHERE id=1",
        (need_cpu, need_mem),
    )
    log_event(conn, "启停单", str(order_id),
              f"启动 → {ORDER_DONE}/{OUTCOME_RUNNING} 舱 {pod_id} 订单 {order_id}",
              {"订单": order_id, "舱": pod_id, "动作": "启动", "状态": ORDER_DONE,
               "结局": OUTCOME_RUNNING, "镜像": img_id,
               "配额增量": {"cpu": need_cpu, "mem": need_mem}})

    # 运行中再对账探针：红则挂红探针缺口，无探针行则挂缺口，绝不默默当绿
    gaps = _evaluate_running(conn, pod_id, order_id)
    return {"id": order_id, "status": ORDER_DONE, "outcome": OUTCOME_RUNNING,
            "note": "启动成功", "gaps": gaps}


def stop_run(conn: sqlite3.Connection, pod_id: int) -> dict:
    get_arm(conn)
    pod = conn.execute("SELECT * FROM pods WHERE id=?", (pod_id,)).fetchone()
    if not pod:
        return {"错误": "舱体不存在"}
    order_id = _insert_order(conn, pod_id, "停止", pod["image_id"], ORDER_DONE,
                             OUTCOME_STOPPED, "停止成功", commit_pod=False)
    if pod["run_state"] == RUNNING:
        for gap in _open_gaps(conn, pod_id, pod["current_order_id"]):
            _close_gap(conn, gap, CLOSE_STOP)
        conn.execute("UPDATE pods SET run_state=?, current_order_id=NULL WHERE id=?",
                     (STOPPED, pod_id))
        conn.execute(
            "UPDATE quotas SET cpu_used=MAX(0, cpu_used-?), mem_used_mb=MAX(0, mem_used_mb-?) WHERE id=1",
            (float(pod["cpu_quota"]), int(pod["mem_quota_mb"])),
        )
    log_event(conn, "启停单", str(order_id),
              f"停止 → {ORDER_DONE}/{OUTCOME_STOPPED} 舱 {pod_id} 订单 {order_id}",
              {"订单": order_id, "舱": pod_id, "动作": "停止", "状态": ORDER_DONE,
               "结局": OUTCOME_STOPPED})
    return {"id": order_id, "status": ORDER_DONE, "outcome": OUTCOME_STOPPED,
            "note": "停止成功", "gaps": []}


def _insert_order(conn: sqlite3.Connection, pod_id: int, action: str, img_id: int | None,
                  status: str, outcome: str, note: str, commit_pod: bool = True) -> int:
    cur = conn.execute(
        """
        INSERT INTO start_orders(pod_id, action, target_image_id, status, outcome, note, created_at)
        VALUES (?,?,?,?,?,?,?)
        """,
        (pod_id, action, img_id, status, outcome, note, now_iso()),
    )
    oid = int(cur.lastrowid)
    if commit_pod:
        log_event(conn, "启停单", str(oid),
                  f"{action} → {status}/{outcome} {note}",
                  {"订单": oid, "舱": pod_id, "动作": action, "状态": status,
                   "结局": outcome, "说明": note})
    return oid


# ---------------- 探针采样（只追加，永不回改旧采样） ----------------

def record_probe(conn: sqlite3.Connection, pod_id: int, color: str,
                 fail_streak: int) -> dict:
    get_arm(conn)
    pod = conn.execute("SELECT * FROM pods WHERE id=?", (pod_id,)).fetchone()
    if not pod:
        return {"错误": "舱体不存在"}
    if color not in (RED, GREEN):
        return {"错误": f"未知探针色:{color}"}

    ts = now_iso()
    # UPSERT：半截运行（无探针行）首报时把探针行补挂上来
    conn.execute(
        """
        INSERT INTO probes(pod_id, color, fail_streak, updated_at)
        VALUES (?,?,?,?)
        ON CONFLICT(pod_id) DO UPDATE SET color=excluded.color,
              fail_streak=excluded.fail_streak, updated_at=excluded.updated_at
        """,
        (pod_id, color, fail_streak, ts),
    )
    run_order_id = pod["current_order_id"] if pod["run_state"] == RUNNING else None
    event_id = log_event(
        conn, "探针采样", str(pod_id),
        f"舱 {pod_id} 探针 {color} 连击 {fail_streak}"
        + (f"（运行订单 {run_order_id}）" if run_order_id else "（非运行态）"),
        {"舱": pod_id, "颜色": color, "连击": fail_streak, "运行订单": run_order_id},
    )
    cur = conn.execute(
        """
        INSERT INTO probe_samples(event_id, pod_id, run_order_id, color, fail_streak, at)
        VALUES (?,?,?,?,?,?)
        """,
        (event_id, pod_id, run_order_id, color, fail_streak, ts),
    )
    sample_id = int(cur.lastrowid)

    gaps_opened: list[dict] = []
    gaps_closed: list[int] = []
    if run_order_id is not None:
        open_gaps = _open_gaps(conn, pod_id, run_order_id)
        if color == RED:
            # 探针行补挂上来：先销无探针行缺口，再按红挂红探针缺口
            for gap in open_gaps:
                if gap["kind"] == GAP_MISSING:
                    _close_gap(conn, gap, CLOSE_PROBE_ATTACHED)
                    gaps_closed.append(gap["gap_no"])
            gaps_opened = _evaluate_running(conn, pod_id, run_order_id, sample_id)
        else:
            for gap in open_gaps:
                reason = CLOSE_GREEN if gap["kind"] == GAP_RED else CLOSE_PROBE_ATTACHED
                _close_gap(conn, gap, reason)
                gaps_closed.append(gap["gap_no"])
    return {"ok": True, "sample_id": sample_id, "opened": gaps_opened,
            "closed_gap_no": gaps_closed}


# ---------------- 对读屏红灯格 ----------------

def align_projection(conn: sqlite3.Connection) -> list[dict]:
    pods = [dict(r) for r in conn.execute(
        """
        SELECT p.id, p.name, p.run_state, p.current_order_id,
               pr.color AS probe_color, pr.fail_streak,
               i.pull_state, o.status AS last_order_status, o.note AS last_order_note,
               o.outcome AS last_order_outcome
        FROM pods p
        LEFT JOIN probes pr ON pr.pod_id = p.id
        LEFT JOIN images i ON i.id = p.image_id
        LEFT JOIN start_orders o ON o.id = (
          SELECT MAX(id) FROM start_orders WHERE pod_id = p.id
        )
        ORDER BY p.id
        """
    ).fetchall()]
    for p in pods:
        gaps = list(conn.execute(
            "SELECT gap_no, kind, status, opened_at, closed_at FROM run_gaps "
            "WHERE pod_id=? ORDER BY id", (p["id"],)
        ).fetchall())
        p["gaps"] = [dict(g) for g in gaps]
        open_gaps = [g for g in p["gaps"] if g["status"] == GAP_OPEN]
        p["open_gaps"] = open_gaps
        if p["run_state"] == RUNNING:
            if p["probe_color"] is None:
                p["red_cell"] = True
                p["red_cell_reason"] = GAP_MISSING
            elif p["probe_color"] == RED:
                p["red_cell"] = True
                p["red_cell_reason"] = GAP_RED
            else:
                p["red_cell"] = False
                p["red_cell_reason"] = None
        else:
            p["red_cell"] = False
            p["red_cell_reason"] = None
        # 互证硬约束：运行中红灯格 必须且只能 由待补缺口支撑
        p["cell_certified"] = (not p["red_cell"]) or len(open_gaps) > 0
        if p["red_cell"] and not open_gaps:
            p["cell_certified"] = False
    return pods


# ---------------- 重放：从事件流重建运行结局 ----------------

def replay(conn: sqlite3.Connection) -> dict:
    """只吃 启停单/探针采样 事件流，重建各舱运行态与待补缺口，供与现态互证。"""
    state: dict[int, dict] = {}

    def ensure(pod_id: int) -> dict:
        return state.setdefault(pod_id, {"run_state": STOPPED, "current_order": None,
                                         "open_kinds": set(), "probe_color": None,
                                         "last_sample": None})

    events = conn.execute(
        "SELECT id, kind, payload FROM events WHERE payload IS NOT NULL ORDER BY id"
    ).fetchall()
    import json as _json
    for ev in events:
        payload = _json.loads(ev["payload"])
        if ev["kind"] == "启停单":
            pod_id, st = payload["舱"], ensure(payload["舱"])
            if payload["动作"] == "启动" and payload["结局"] == OUTCOME_RUNNING:
                st["run_state"] = RUNNING
                st["current_order"] = payload["订单"]
                st["open_kinds"] = set()
            elif payload["动作"] == "停止":
                st["run_state"] = STOPPED
                st["current_order"] = None
                st["open_kinds"] = set()
        elif ev["kind"] == "探针采样":
            pod_id, st = payload["舱"], ensure(payload["舱"])
            st["probe_color"] = payload["颜色"]
            st["last_sample"] = {"颜色": payload["颜色"], "连击": payload["连击"]}
            if st["run_state"] == RUNNING:
                if payload["颜色"] == RED:
                    st["open_kinds"].discard(GAP_MISSING)
                    st["open_kinds"].add(GAP_RED)
                else:
                    st["open_kinds"].discard(GAP_RED)
                    st["open_kinds"].discard(GAP_MISSING)
        elif ev["kind"] == "缺口挂出":
            st = ensure(payload["舱"])
            if st["run_state"] == RUNNING:
                st["open_kinds"].add(payload["类别"])
        elif ev["kind"] == "缺口补齐":
            st = ensure(payload["舱"])
            st["open_kinds"].discard(payload["类别"])

    replay_view = {
        pod_id: {**s, "open_kinds": sorted(s["open_kinds"])}
        for pod_id, s in sorted(state.items())
    }
    return replay_view


def cross_check(conn: sqlite3.Connection) -> list[dict]:
    """已运行态 / 探针行（含采样）/ 对读屏红灯格 三方互证。"""
    live = {p["id"]: p for p in align_projection(conn)}
    replayed = replay(conn)
    verdict = []
    for pod_id, p in live.items():
        r = replayed.get(pod_id, {"run_state": STOPPED, "open_kinds": [],
                                  "probe_color": None})
        live_kinds = sorted(g["kind"] for g in p["open_gaps"])
        probe = conn.execute("SELECT * FROM probes WHERE pod_id=?", (pod_id,)).fetchone()
        last_sample = conn.execute(
            "SELECT color, fail_streak FROM probe_samples WHERE pod_id=? ORDER BY id DESC LIMIT 1",
            (pod_id,),
        ).fetchone()
        checks = {
            "运行态_事件重放一致": p["run_state"] == r["run_state"],
            "缺口_事件重放一致": live_kinds == r["open_kinds"],
            "探针行_末采样一致": (
                probe is None and last_sample is None
            ) or (probe is not None and last_sample is not None
                  and probe["color"] == last_sample["color"]
                  and probe["fail_streak"] == last_sample["fail_streak"]),
            "红灯格_有缺口支撑": p["cell_certified"],
            "红灯格与缺口严格互证": p["red_cell"] == (len(live_kinds) > 0),
        }
        verdict.append({
            "pod_id": pod_id,
            "name": p["name"],
            "run_state": p["run_state"],
            "probe_color": p["probe_color"],
            "red_cell": p["red_cell"],
            "open_gap_kinds": live_kinds,
            "replay_open_kinds": r["open_kinds"],
            "checks": checks,
            "all_pass": all(checks.values()),
        })
    return verdict
