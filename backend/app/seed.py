from __future__ import annotations
from app.db import connect, init_schema
from app.services.common import now_iso


def seed_if_empty() -> None:
    conn = connect()
    init_schema(conn)
    n = conn.execute("SELECT COUNT(*) AS c FROM pods").fetchone()["c"]
    if n:
        # 既有库也要收口：回收无单可核的假运行宣称、补挂连红缺口（留痕）
        from app.services import lifecycle
        lifecycle.startup_reconcile(conn)
        conn.commit()
        conn.close()
        return
    ts = now_iso()
    conn.execute(
        "INSERT INTO images(name, tag, pull_state, layers_done, layers_total, ready_at) VALUES (?,?,?,?,?,?)",
        ("app/core", "1.4.2", "已就绪", 4, 4, ts),
    )
    conn.execute(
        "INSERT INTO images(name, tag, pull_state, layers_done, layers_total, ready_at) VALUES (?,?,?,?,?,?)",
        ("app/worker", "0.9.1", "拉取中", 2, 4, None),
    )
    conn.execute(
        "INSERT INTO pods(name, image_id, run_state, sidecar, cpu_quota, mem_quota_mb) VALUES (?,?,?,?,?,?)",
        ("web-a", 1, "已停止", "log-ship", 0.5, 256),
    )
    conn.execute(
        "INSERT INTO pods(name, image_id, run_state, sidecar, cpu_quota, mem_quota_mb) VALUES (?,?,?,?,?,?)",
        ("worker-b", 2, "已停止", None, 1.0, 512),
    )
    # 无探针行舱：用于演示「半截运行开了探针行未挂」
    conn.execute(
        "INSERT INTO pods(name, image_id, run_state, sidecar, cpu_quota, mem_quota_mb) VALUES (?,?,?,?,?,?)",
        ("edge-c", 1, "已停止", None, 0.25, 128),
    )
    conn.execute(
        "INSERT INTO probes(pod_id, color, fail_streak, updated_at) VALUES (?,?,?,?)",
        (1, "绿", 0, ts),
    )
    conn.execute(
        "INSERT INTO probes(pod_id, color, fail_streak, updated_at) VALUES (?,?,?,?)",
        (2, "红", 3, ts),
    )
    # 初始探针同样落只追加采样，保证「探针行_末采样一致」对种子数据成立
    for pod_id, color, streak in ((1, "绿", 0), (2, "红", 3)):
        ev = conn.execute(
            "INSERT INTO events(kind, ref, detail, at, payload) VALUES (?,?,?,?,?)",
            ("探针采样", str(pod_id), f"舱 {pod_id} 初始探针 {color}", ts,
             f'{{"舱": {pod_id}, "颜色": "{color}", "连击": {streak}, "运行订单": null}}'),
        )
        conn.execute(
            "INSERT INTO probe_samples(event_id, pod_id, run_order_id, color, fail_streak, at) "
            "VALUES (?,?,?,?,?,?)",
            (ev.lastrowid, pod_id, None, color, streak, ts),
        )
    conn.execute(
        "INSERT INTO quotas(id, cpu_used, cpu_limit, mem_used_mb, mem_limit_mb) VALUES (1,?,?,?,?)",
        (1.2, 4.0, 768, 2048),
    )
    conn.execute(
        "INSERT INTO restart_policy(id, mode, backoff_sec) VALUES (1,?,?)",
        ("失败重启", 8),
    )
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?,?)",
        ("probe_fail_threshold", "3"),
    )
    # 命运互斥落定：B 臂（允许运行中挂红灯缺口），禁止混绑
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?,?)",
        ("run_probe_arm", "B"),
    )
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        ("种子", "系统", "舱隙底座初始化", ts),
    )
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at, payload) VALUES (?,?,?,?,?)",
        ("定臂", None, "命运互斥落定：B 臂（允许运行中挂红灯缺口）", ts,
         '{"落定臂": "B", "拒绝": "A 臂（红则整笔回退）未落定，禁止混绑"}'),
    )
    conn.commit()
    conn.close()
