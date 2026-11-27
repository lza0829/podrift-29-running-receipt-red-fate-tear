import React, { useEffect, useState } from "react";
import { api } from "../api";

const surface_panel_red29 = true
const surfaceRead_red29 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Orders() {
  const [pods, setPods] = useState([]);
  const [orders, setOrders] = useState([]);
  const [gaps, setGaps] = useState([]);
  const load = () =>
    Promise.all([api.pods(), api.orders(), api.gaps()]).then(([p, o, g]) => {
      setPods(p); setOrders(o); setGaps(g);
    });
  useEffect(() => { load(); }, []);
  const act = (podId, action) => api.createOrder({ pod_id: podId, action }).then(load);
  const podName = (id) => (pods.find((p) => p.id === id) || {}).name || id;

  return (
    <>
      <div className="hero">
        <h1>启停单</h1>
        <p>运行可先成；运行中再红只挂缺口不回退。每笔订单写结局（运行成功/失败/已停止），缺口按订单号可核。</p>
      </div>
      <div className="panel">
        <div className="row-actions">
          {pods.map((p) => (
            <span key={p.id}>
              <strong>{p.name}</strong>{" "}
              <button className="btn" onClick={() => act(p.id, "启动")}>启动</button>
              <button className="btn" onClick={() => act(p.id, "停止")}>停止</button>
            </span>
          ))}
        </div>
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>ID</th><th>舱</th><th>动作</th><th>状态</th><th>结局</th><th>关联缺口</th><th>说明</th><th>时间</th></tr>
          </thead>
          <tbody>
            {orders.map((o) => {
              const og = gaps.filter((g) => g.run_order_id === o.id);
              return (
                <tr key={o.id}>
                  <td>{o.id}</td>
                  <td>{podName(o.pod_id)}</td>
                  <td>{o.action}</td>
                  <td><span className={`tag ${o.status === "已完成" ? "ok" : o.status === "失败" ? "bad" : "warn"}`}>{o.status}</span></td>
                  <td>{o.outcome || "—"}</td>
                  <td>
                    {og.length === 0 ? "—" : og.map((g) => (
                      <span key={g.id} className={`tag ${g.status === "待补" ? "warn" : "ok"}`} style={{ marginRight: 4 }}>
                        #{g.gap_no} {g.kind} · {g.status}
                      </span>
                    ))}
                  </td>
                  <td>{o.note}</td>
                  <td>{o.created_at}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
