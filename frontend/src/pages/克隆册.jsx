import React, { useCallback, useEffect, useRef, useState } from "react";
import { get, post } from "../api.js";

const 夹具单 = [
  "clone_void_ok",
  "clone_void_leak",
  "clone_void_halfwrite",
  "clone_void_resume_leak",
  "clone_void_neighbor_cross",
  "clone_void_race",
];

function 错文(e) {
  const t = String(e && e.message ? e.message : e);
  try {
    const j = JSON.parse(t);
    if (j && j.detail) {
      return typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail, null, 0);
    }
  } catch {
    /* 非 JSON 错误文本原样展示 */
  }
  return t;
}

function 徽({ 态 }) {
  const 红 = 态 === "红" || 态 === "已清" || 态 === "作废";
  return <span className={`徽 ${红 ? "徽-红" : "徽-绿"}`}>{态}</span>;
}

export default function 克隆册() {
  const [rows, setRows] = useState([]);
  const [核, set核] = useState(null);
  const [错, set错] = useState("");
  const [果, set果] = useState(null);
  const [自动, set自动] = useState(false);
  const [忙, set忙] = useState("");
  const 定时器 = useRef(null);

  const 刷册 = useCallback(async () => {
    const d = await get("/克隆作废册");
    setRows(d.行 || []);
  }, []);

  const 刷核 = useCallback(async () => {
    set核(await get("/作废核对"));
  }, []);

  const 全刷 = useCallback(async () => {
    set错("");
    await Promise.all([刷册(), 刷核().catch(() => null)]);
  }, [刷册, 刷核]);

  useEffect(() => {
    全刷().catch((e) => set错(错文(e)));
  }, [全刷]);

  useEffect(() => {
    if (自动) {
      定时器.current = setInterval(() => {
        刷册().catch(() => null);
      }, 1000);
    }
    return () => clearInterval(定时器.current);
  }, [自动, 刷册]);

  const 包动作 = async (名, fn) => {
    set忙(名);
    set错("");
    try {
      const r = await fn();
      await 刷册();
      return r;
    } catch (e) {
      set错(错文(e));
      throw e;
    } finally {
      set忙("");
    }
  };

  const 新克隆 = async () => {
    try {
      const r = await 包动作("新克隆入口", () => post("/新克隆入口", {}));
      set果({ 色: "绿", 标题: `新克隆入口放行（绿）`, 项: [
        ["克隆号", r.克隆号], ["续凭号", r.续凭号], ["来源快照", r.来源快照],
        ["超时毫秒", String(r.超时毫秒)],
      ] });
      刷核().catch(() => null);
    } catch {
      /* 错已展示 */
    }
  };

  const 续启 = async (row) => {
    try {
      const r = await 包动作(`旧克隆续启-${row.克隆号}`, () =>
        post("/旧克隆续启", { 克隆号: row.克隆号, 续凭号: row.续凭号 }));
      const 红 = r.态 === "红";
      set果({ 色: 红 ? "红" : "绿", 标题: `${row.克隆号} · 旧克隆续启${红 ? "判红（硬闸拦截）" : "放行（绿）"}`, 项: [
        ["克隆号", r.克隆号],
        ["废回号（同屏回显）", r.废回号 || "—"],
        ["错码", r.错码 || "—"],
        ["占用态", r.占用态 || row.占用态],
      ] });
      刷核().catch(() => null);
    } catch {
      /* 错已展示 */
    }
  };

  const 扫描 = async () => {
    try {
      const r = await 包动作("超时扫描", () => post("/超时扫描", {}));
      const 废 = (r.作废 || []).filter((x) => x.ok);
      set果({ 色: 废.length ? "红" : "绿", 标题: `超时扫描一轮：到期 ${r.到期数}，作废 ${废.length}`, 项:
        废.length
          ? 废.map((x) => [`${x.克隆号} → 废回号`, x.废回号 || x.错码 || ""])
          : [["扫描时钟", "后端 time.monotonic（非页面倒计时像素）"], ["结果", "无到期克隆"]],
      });
      刷核().catch(() => null);
    } catch {
      /* 错已展示 */
    }
  };

  const 载夹具 = async (名) => {
    try {
      const r = await 包动作(`载入-${名}`, () => post("/载入作废夹具", { 夹具: 名 }));
      const h = r.拉起核对 || {};
      set果({ 色: "绿", 标题: `已载入夹具 ${名}（头阈值 ${r.头超时毫秒}ms）并完成拉起核对`, 项: [
        ["完整回执数", String(h.完整回执数 ?? "—")],
        ["半写回执数", String(h.半写回执数 ?? "—")],
        ["核对点", (h.检查点 || []).map((p) => `${p.核对点}:${p.克隆号 || ""}`).join("；") || "无"],
      ] });
      刷核().catch(() => null);
    } catch {
      /* 错已展示 */
    }
  };

  return (
    <div className="卡">
      <h2>克隆册 · 克隆超时作废回执闸</h2>
      <p>
        占用倒计时归零由后端单调钟扫描作废：<b>清占用与写「废回」回执同事务</b>；
        旧克隆续启必核回执表，无回执/半写/邻串一律判红；新克隆走独立入口可绿。
      </p>
      <div className="提示条">
        阈值契约：短超时 <b>80ms</b> 写入夹具头（clone_void_*.json 的 头.超时毫秒，可断言）。
        扫描时钟 = 后端 <span className="号码">time.monotonic</span> 真实单调钟 + 扫描线程，
        <b>禁止使用页面倒计时像素/帧号</b>，帧号也不入库冒充回执。
        号段分键：克隆号 <span className="号码">克-*</span> ｜ 续启凭证 <span className="号码">续凭-*</span> ｜
        作废回执 <span className="号码">废回-*</span>，三段互不混。
      </div>
      {错 && <p className="错">{错}</p>}

      <div className="钮行">
        <button className="键 键-新" data-键="新克隆入口" onClick={新克隆} disabled={!!忙}>
          {忙 === "新克隆入口" ? "新克隆中…" : "＋ 新克隆入口（绿键）"}
        </button>
        <button className="键 键-扫" data-键="超时扫描" onClick={扫描} disabled={!!忙}>
          {忙 === "超时扫描" ? "扫描中…" : "⏱ 超时扫描一轮"}
        </button>
        <button onClick={() => set自动((v) => !v)} className={自动 ? "主" : ""}>
          {自动 ? "停止每秒刷新" : "开启每秒刷新"}
        </button>
        <button onClick={() => 全刷().catch((e) => set错(错文(e)))}>刷新</button>
        <button onClick={() => 刷核().catch((e) => set错(错文(e)))}>作废核对</button>
      </div>

      <div className="夹具行">
        <span>载入夹具（正负两袋样本）：</span>
        {夹具单.map((名) => (
          <button key={名} className="键 键-夹" data-夹具={名} onClick={() => 载夹具(名)} disabled={!!忙}>
            {名.replace("clone_void_", "")}
          </button>
        ))}
      </div>

      {果 && (
        <div className={`结果条 ${果.色}`} data-结果色={果.色}>
          <div><徽 态={果.色 === "绿" ? "绿" : "红"} /> <b>{果.标题}</b></div>
          {果.项.map(([k, v], i) => (
            <div key={i}><span className="号码">{k}</span>：<b>{String(v ?? "")}</b></div>
          ))}
        </div>
      )}

      <div className="表壳">
        <table className="核点表">
          <thead>
            <tr>
              <th>克隆号（同屏）</th>
              <th>作废列 · 废回号 / 作废时 / 回执态</th>
              <th>占用列 · 占用态 / 续凭号</th>
              <th>超时ms</th>
              <th>旧克隆续启键（蓝键）</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr><td colSpan={5} className="空">暂无克隆行——点「新克隆入口」或载入夹具。</td></tr>
            )}
            {rows.map((r) => {
              const 已废 = !!r.废回号;
              return (
                <tr key={r.克隆号} data-克隆号={r.克隆号}>
                  <td className="号码"><b>{r.克隆号}</b></td>
                  <td className={已废 ? "格-废" : "格-废空"} data-列="作废">
                    {已废 ? (
                      <>
                        <span className="号码">{r.废回号}</span>
                        <span className="副">{r.作废时} · {r.回执态 || "完整"}</span>
                        </>
                      ) : (
                        <>无废回<span className="副">{r.回执态 ? `回执态：${r.回执态}` : "作废回执栏空"}</span></>
                      )}
                  </td>
                  <td data-列="占用">
                    <span className={r.占用态 === "占用中" ? "占-中" : "占-清"}>{r.占用态}</span>
                    <span className="副 号码" style={{ display: "block" }}>{r.续凭号 || "—"}</span>
                  </td>
                  <td>{r.超时毫秒 ?? 80}</td>
                  <td>
                    <button
                      className="键 键-续"
                      data-键="旧克隆续启"
                      data-克隆号={r.克隆号}
                      onClick={() => 续启(r)}
                      disabled={!!忙}
                    >
                      旧克隆续启
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {核 && (
        <div className="核区">
          <h3 style={{ margin: "0 0 8px", fontSize: 16 }}>
            同批核证：克隆册 · 快照簿引用列 · 影卷核
            <span className={`核位-${核.核对位 === "通过" ? "通过" : "未齐"}`}>　核对位：{核.核对位}</span>
          </h3>
          <div className="表壳">
            <table className="核点表">
              <thead>
                <tr><th>核对点</th><th>克隆号</th><th>废回号</th><th>结果/详情</th></tr>
              </thead>
              <tbody>
                {(核.核对点 || []).map((p, i) => (
                  <tr key={i}>
                    <td>{p.核对点}</td>
                    <td className="号码">{p.克隆号 || "—"}</td>
                    <td className="号码">{p.废回号 || "—"}</td>
                    <td>{p.结果}{p.错码 ? `（${p.错码}）` : ""}{p.引用和 != null ? `；引用和=${p.引用和} 克隆数=${p.克隆数}` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
