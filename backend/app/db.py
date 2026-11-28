from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 打红 / 启停 / 切镜像交错时，写锁等待而不是立即报 database is locked
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS images (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          tag TEXT NOT NULL,
          pull_state TEXT NOT NULL,
          layers_done INTEGER NOT NULL DEFAULT 0,
          layers_total INTEGER NOT NULL DEFAULT 4,
          ready_at TEXT
        );
        CREATE TABLE IF NOT EXISTS pods (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          image_id INTEGER,
          run_state TEXT NOT NULL,
          sidecar TEXT,
          cpu_quota REAL NOT NULL DEFAULT 1.0,
          mem_quota_mb INTEGER NOT NULL DEFAULT 512,
          FOREIGN KEY(image_id) REFERENCES images(id)
        );
        CREATE TABLE IF NOT EXISTS start_orders (
          id INTEGER PRIMARY KEY,
          pod_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          target_image_id INTEGER,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );
        CREATE TABLE IF NOT EXISTS probes (
          id INTEGER PRIMARY KEY,
          pod_id INTEGER NOT NULL UNIQUE,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );
        CREATE TABLE IF NOT EXISTS quotas (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          cpu_used REAL NOT NULL,
          cpu_limit REAL NOT NULL,
          mem_used_mb INTEGER NOT NULL,
          mem_limit_mb INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS restart_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          backoff_sec INTEGER NOT NULL DEFAULT 5
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );

        -- B 臂新增：探针采样流水（只追加，永不改色；禁止只改运行后探针色）
        CREATE TABLE IF NOT EXISTS probe_samples (
          id INTEGER PRIMARY KEY,
          event_id INTEGER NOT NULL,
          pod_id INTEGER NOT NULL,
          run_order_id INTEGER,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL,
          at TEXT NOT NULL,
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );

        -- B 臂新增：红灯缺口台账（启停单与对读屏红灯格共同引用的真源）
        CREATE TABLE IF NOT EXISTS run_gaps (
          id INTEGER PRIMARY KEY,
          gap_no INTEGER NOT NULL,
          pod_id INTEGER NOT NULL,
          run_order_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          opened_event_id INTEGER NOT NULL,
          opened_sample_id INTEGER,
          opened_at TEXT NOT NULL,
          status TEXT NOT NULL,
          closed_event_id INTEGER,
          closed_at TEXT,
          FOREIGN KEY(pod_id) REFERENCES pods(id),
          FOREIGN KEY(run_order_id) REFERENCES start_orders(id)
        );
        -- 同一笔运行、同一类缺口至多一个待补：并发翻转也不会挂重
        CREATE UNIQUE INDEX IF NOT EXISTS ux_run_gap_open
          ON run_gaps(pod_id, run_order_id, kind) WHERE status = '待补';
        """
    )
    # 老库平滑加列
    _add_column(conn, "events", "payload", "payload TEXT")
    _add_column(conn, "pods", "current_order_id", "current_order_id INTEGER")
    _add_column(conn, "start_orders", "outcome", "outcome TEXT")

    # 老库回填：探针行恒有末采样可互证（仅补从未采样过的舱）
    legacy = conn.execute(
        """
        SELECT pr.pod_id, pr.color, pr.fail_streak, pr.updated_at
        FROM probes pr
        WHERE NOT EXISTS (SELECT 1 FROM probe_samples s WHERE s.pod_id = pr.pod_id)
        """
    ).fetchall()
    for r in legacy:
        ev = conn.execute(
            "INSERT INTO events(kind, ref, detail, at, payload) VALUES (?,?,?,?,?)",
            ("探针采样", str(r["pod_id"]),
             f"舱 {r['pod_id']} 历史探针回填 {r['color']}", r["updated_at"],
             f'{{"舱": {r["pod_id"]}, "颜色": "{r["color"]}", "连击": {r["fail_streak"]}, "运行订单": null}}'),
        )
        conn.execute(
            "INSERT INTO probe_samples(event_id, pod_id, run_order_id, color, fail_streak, at) "
            "VALUES (?,?,?,?,?,?)",
            (ev.lastrowid, r["pod_id"], None, r["color"], r["fail_streak"], r["updated_at"]),
        )
