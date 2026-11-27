import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Gaps() {
  const [gaps, setGaps] = useState([]);
  const [arm, setArm] = useState(null);
  useEffect(() => {
    api.gaps().then(setGaps);
    api.arm().then(setArm);
  }, []);
  return (
    <>
      <div className="hero">
        <h1>红灯缺口台账</h1>
        <p>
          定臂 {arm?.["定臂"]}：{arm?.["说明"]}。缺口挂出/补齐全程留痕，
          与启停单、对读屏运行中红灯格互证；不默默当绿，也不与回退臂混绑。
        </p>
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>缺口号</th><th>舱</th><th>运行订单</th><th>类别</th><th>状态</th><th>挂出于</th><th>补齐于</th></tr>
          </thead>
          <tbody>
            {gaps.map((g) => (
              <tr key={g.id}>
                <td>#{g.gap_no}</td>
                <td>{g.pod_name}</td>
                <td>{g.run_order_id}（{g.order_outcome}）</td>
                <td>{g.kind}</td>
                <td><span className={`tag ${g.status === "待补" ? "warn" : "ok"}`}>{g.status}</span></td>
                <td>{g.opened_at}</td>
                <td>{g.closed_at || "—"}</td>
              </tr>
            ))}
            {gaps.length === 0 && <tr><td colSpan={7}>暂无缺口</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
