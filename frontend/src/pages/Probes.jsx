import React, { useEffect, useState } from "react";
import { api } from "../api";

const surface_panel_red29 = true
const surfaceRead_red29 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Probes() {
  const [rows, setRows] = useState([]);
  const [msg, setMsg] = useState("");
  const load = () => Promise.all([api.probes(), api.pods()]).then(([pr, pods]) => {
    const podMap = Object.fromEntries(pods.map((p) => [p.id, p]));
    setRows(pr.map((r) => ({ ...r, pod: podMap[r.pod_id] })));
  });
  useEffect(() => { load(); }, []);

  const act = async (podId, color, streak) => {
    const r = await api.setProbe(podId, { color, fail_streak: streak });
    setMsg(
      r["错误"] ? `被拒：${r["错误"]}`
        : `采样 #${r.sample_id} 已留痕；新挂缺口 ${r.opened?.length || 0} 个，补齐缺口 ${(r.closed_gap_no || []).length} 个（历史采样不回改）`
    );
    await load();
  };

  return (
    <>
      <div className="hero">
        <h1>探针灯</h1>
        <p>每次置色都是一条只追加采样。运行中置红 → 挂红探针缺口；置绿 → 补齐缺口；禁止只改运行后探针色。</p>
        {msg && <p className="tag warn">{msg}</p>}
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>舱</th><th>运行态</th><th>颜色</th><th>失败连击</th><th>更新</th><th>待补缺口</th><th></th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.pod_id}>
                <td>{r.pod_name}</td>
                <td>{r.pod?.run_state || "—"}</td>
                <td><span className={`tag ${r.color === "绿" ? "ok" : "bad"}`}>{r.color}</span></td>
                <td>{r.fail_streak}</td>
                <td>{r.updated_at}</td>
                <td>
                  {(r.pod?.open_gaps || []).length === 0 ? "—"
                    : r.pod.open_gaps.map((g) => (
                      <span key={g.gap_no} className="tag warn" style={{ marginRight: 4 }}>#{g.gap_no} {g.kind}</span>
                    ))}
                </td>
                <td>
                  <button className="btn" onClick={() => act(r.pod_id, "绿", 0)}>置绿（采样）</button>
                  <button className="btn" onClick={() => act(r.pod_id, "红", (r.fail_streak || 0) + 1)}>置红（采样）</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
