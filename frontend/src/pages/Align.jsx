import React, { useEffect, useState } from "react";
import { api } from "../api";

const surface_panel_red29 = true
const surfaceRead_red29 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Align() {
  const [data, setData] = useState(null);
  const [check, setCheck] = useState(null);
  const [replay, setReplay] = useState(null);
  const load = () =>
    Promise.all([api.align(), api.crossCheck(), api.replay()]).then(([a, c, r]) => {
      setData(a); setCheck(c); setReplay(r);
    });
  useEffect(() => { load(); }, []);
  if (!data || !check) return null;

  return (
    <>
      <div className="hero">
        <h1>对读屏</h1>
        <p>
          定臂 <strong>{data["定臂"]}</strong>：{data["定臂说明"]}
          。运行中红灯格只由待补缺口支撑，绝不默默当绿。
        </p>
        <div className="row-actions">
          <button className="btn" onClick={load}>重新对读</button>
          <span className={`tag ${check["全部通过"] ? "ok" : "bad"}`}>
            三方互证：{check["全部通过"] ? "全部通过" : "存在不一致"}
          </span>
        </div>
      </div>

      <div className="panel">
        <table>
          <thead>
            <tr><th>舱</th><th>运行</th><th>探针</th><th>运行中红灯格</th><th>待补缺口</th><th>镜像</th><th>最近启停</th></tr>
          </thead>
          <tbody>
            {data["舱体投影"].map((r) => (
              <tr key={r.id}>
                <td>{r.name}</td>
                <td><span className={`tag ${r.run_state === "运行中" ? "ok" : "warn"}`}>{r.run_state}</span></td>
                <td>
                  {r.probe_color
                    ? <span className={`tag ${r.probe_color === "绿" ? "ok" : "bad"}`}>{r.probe_color} · {r.fail_streak}</span>
                    : <span className="tag bad">无探针行</span>}
                </td>
                <td>
                  {r.red_cell ? (
                    <span className="tag bad">红灯格 · {r.red_cell_reason}
                      {r.cell_certified ? "（已挂缺口可核）" : "（缺缺口！不可默默当绿）"}
                    </span>
                  ) : <span className="tag ok">非红灯格</span>}
                </td>
                <td>
                  {r.open_gaps.length === 0 ? "—" : r.open_gaps.map((g) => (
                    <span key={g.gap_no} className="tag warn" style={{ marginRight: 4 }}>
                      #{g.gap_no} {g.kind}
                    </span>
                  ))}
                </td>
                <td>{r.pull_state}</td>
                <td>{r.last_order_status || "—"} / {r.last_order_outcome || "—"} {r.last_order_note || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>互证明细（已运行态 / 运行后探针行 / 红灯格）</h3>
        <table>
          <thead>
            <tr><th>舱</th><th>现态待补</th><th>事件重放待补</th><th>各项核验</th><th>结论</th></tr>
          </thead>
          <tbody>
            {check["明细"].map((v) => (
              <tr key={v.pod_id}>
                <td>{v.name}</td>
                <td>{v.open_gap_kinds.join("、") || "—"}</td>
                <td>{v.replay_open_kinds.join("、") || "—"}</td>
                <td style={{ fontSize: 12 }}>
                  {Object.entries(v.checks).map(([k, ok]) => (
                    <div key={k} className={ok ? "" : "bad"}>{ok ? "✓" : "✗"} {k}</div>
                  ))}
                </td>
                <td><span className={`tag ${v.all_pass ? "ok" : "bad"}`}>{v.all_pass ? "通过" : "失败"}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        {replay && (
          <p style={{ fontSize: 12, opacity: 0.75 }}>
            重放口径：仅消费事件流（启停单/探针采样/缺口挂出/补齐）重建运行结局，与现态对读，不直接读现态表。
          </p>
        )}
      </div>
    </>
  );
}
