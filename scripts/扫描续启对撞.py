#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付件三：scripts/扫描续启对撞.py

超时扫描线程 与 旧克隆续启线程 真实对撞 + 正负两袋贯通。

架构（唯一贯彻）：作废回执权威跟扫描器侧——扫描在 BEGIN IMMEDIATE 事务内
「清占用 + 写废回回执」同成；续启闸在同一把即时锁内先核回执表再核占用键，
交错对撞败方不可能无回执续绿。

用法：
    python3 scripts/扫描续启对撞.py                # 全跑，轮数取 clone_void_race 头/配置（24）
    python3 scripts/扫描续启对撞.py --轮数 6        # 快速冒烟
    python3 scripts/扫描续启对撞.py --袋 正         # 只跑正袋
    python3 scripts/扫描续启对撞.py --袋 负         # 只跑负袋

只依赖标准库 + backend/app/modules/克隆超时作废 引擎；以 `python3 -I` 亦可运行。
退出码 0 = 全部断言通过；非 0 = 有失败袋。
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.modules.克隆超时作废 import (  # noqa: E402
    回执前缀,
    错码_半写,
    错码_回执空,
    错码_已作废,
    错码_到期,
    错码_邻串,
    作废异常,
    作废台,
    打开连接,
    载夹具,
    从夹具建台,
    备样主链,
)

绿 = "\033[32m"
红 = "\033[31m"
黄 = "\033[33m"
蓝 = "\033[34m"
复位 = "\033[0m"


def  ok(cond: bool) -> str:
    return f"{绿}✓{复位}" if cond else f"{红}✗{复位}"


class 核验袋:
    def __init__(self, 名: str):
        self.名 = 名
        self.问题: list[str] = []
        self.断言数 = 0

    def 检查(self, cond: bool,  msg: str) -> bool:
        self.断言数 += 1
        print(f"    {ok(cond)} {msg}")
        if not cond:
            self.问题.append(msg)
        return cond

    def 摘要(self) -> bool:
        通过 = not self.问题
        标 = f"{绿}PASS{复位}" if 通过 else f"{红}FAIL{复位}"
        print(f"  → {self.名}：{self.断言数} 项断言，{标}" + (f"，问题 {len(self.问题)}" if self.问题 else ""))
        return 通过


def 打印同屏(台: 作废台, 标题: str) -> None:
    """废回号与克隆号同屏；作废列（废回号/作废时）与占用列（占用态）分行着色语义。"""
    print(f"    {蓝}[同屏] {标题}（克隆号 ‖ 作废列:废回号/作废时 ‖ 占用列:占用态/续凭号）{复位}")
    for r in 台.同屏册():
        废列 = f"{红}{r['废回号'] or '—'}{复位} @ {r['作废时'] or '—'}" if r["废回号"] else f"{黄}无废回{复位}"
        占色 = 绿 if r["占用态"] == "占用中" else 红
        占列 = f"{占色}{r['占用态']}{复位} / {r['续凭号'] or '—'}"
        print(f"      {r['克隆号']} ‖ {废列} ‖ {占列}")


def 临时库(前缀: str) -> tuple[Path, Path]:
    d = Path(tempfile.mkdtemp(prefix=前缀))
    return d, d / "影卷.db"


def 并发续启(路径: Path, 键列表: list[tuple[str, str]], 次数: int, 并发: int,
             袋: 核验袋, 标签: str, 期望码: str | None = None) -> list[dict]:
    """多线程对同一库并发旧克隆续启；每个线程独立连接/台。"""
    结果: list[dict] = []
    锁 = threading.Lock()
    屏障 = threading.Barrier(max(1, 并发))
    每工 = max(1, (次数 + 并发 - 1) // 并发)

    def 工( wid: int) -> None:
        c = 打开连接(路径)
        t = 作废台(c, 建表=False)
        try:
            屏障.wait()
            for i in range(每工):
                克, 键 = 键列表[(wid + i) % len(键列表)]
                r = t.旧克隆续启(克, 键)
                with 锁:
                    结果.append(r)
        finally:
            c.close()

    线程 = [threading.Thread(target=工, args=(w,), name=f"续启冲击-{标签}-{w}") for w in range(并发)]
    t0 = time.monotonic()
    for t in 线程:
        t.start()
    for t in 线程:
        t.join(30)
    耗时 = time.monotonic() - t0
    绿次 = [r for r in 结果 if r.get("态") == "绿"]
    袋.检查(len(绿次) == 0, f"{标签}：{len(结果)} 次并发续启（{并发} 线程，{耗时*1000:.0f}ms）绿次数=0（实际 {len(绿次)}）")
    if 期望码:
        坏码 = [r for r in 结果 if r.get("错码") != 期望码]
        袋.检查(len(坏码) == 0, f"{标签}：全部判 {期望码}（异常码 {len(坏码)} 条：{[r.get('错码') for r in 坏码[:3]]}）")
    return 结果


# ---------------------------------------------------------------- 正袋

def 正袋_ok夹具真实归零(袋: 核验袋, 阈值: int) -> None:
    print(f"\n── 正袋 A：clone_void_ok 真实 {阈值}ms 归零 → 扫描作废 → 旧续启红 ──")
    d, p = 临时库("cowvoid-pos-ok-")
    c = 打开连接(p)
    try:
        fx = 载夹具("clone_void_ok")
        台 = 从夹具建台(c, fx)
        袋.检查(int(fx["头"]["超时毫秒"]) == 阈值 == 80, "clone_void_ok 夹具头超时毫秒=80 且与运行阈值一致")
        time.sleep(阈值 / 1000.0 + 0.08)  # 真实单调钟越过 80ms 截止
        扫 = 台.扫一轮()
        袋.检查(扫["到期数"] == 1 and len(扫["作废"]) == 1, f"扫描命中 1 个到期克隆（到期数={扫['到期数']}）")
        if not 扫["作废"]:
            return
        废 = 扫["作废"][0]
        袋.检查(废.get("ok") is True and str(废.get("废回号", "")).startswith(回执前缀 + "-"),
                f"扫描对外作废成功且带出废回号：{废.get('废回号')}")
        袋.检查(废.get("占用态") == "已清", "作废同事务后占用列=已清")
        键 = fx["续启冲击"]["旧克隆键"]
        r = 台.旧克隆续启(键["克隆号"], 键["续凭号"])
        袋.检查(r["态"] == "红" and r["错码"] == 错码_已作废, f"作废后旧克隆续启必红/{错码_已作废}（实际 {r['态']}/{r.get('错码')}）")
        袋.检查(r["废回号"] == 废["废回号"], "红结果回显的废回号与回执表一致（废回号与克隆号同屏）")
        打印同屏(台, "clone_void_ok")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 正袋_线程对撞与收口(袋: 核验袋, 轮数参数: int) -> None:
    print("\n── 正袋 B：clone_void_race 扫描线程 × 续启线程多连接对撞 + 联调收口（先红后绿）──")
    race = 载夹具("clone_void_race")
    cfg = race["对撞"]
    阈值 = int(race["头"]["超时毫秒"])
    轮数 = 轮数参数 or int(cfg["轮数"])
    边界轮数 = 轮数参数 or int(cfg.get("归零瞬间对撞轮数", 16))
    归零后等待 = (int(cfg.get("归零后额外等待毫秒", 20)) + 阈值) / 1000.0
    rng = random.Random(20261203)
    print(f"    clone_void_race 头阈值={阈值}ms；配置轮数={cfg['轮数']}，本次运行轮数={轮数}；"
          f"边界前等待={cfg['边界前等待毫秒']}ms，续启抖动={cfg['续启抖动毫秒']}ms，"
          f"扫描间隔={cfg['扫描轮询间隔毫秒']}ms")
    袋.检查(阈值 == 80, "对撞阈值取自夹具头且为 80ms（扫描时钟=time.monotonic，非页面像素）")

    d, p = 临时库("cowvoid-pos-race-")
    c = 打开连接(p)
    绿当场 = 0
    try:
        台 = 作废台(c, 超时毫秒=阈值)
        备样主链(c)
        快照 = c.execute("SELECT 快照号 FROM 快照簿 WHERE 态 IN ('活','封印') LIMIT 1").fetchone()["快照号"]
        等前 = cfg["边界前等待毫秒"] / 1000.0
        抖动区间 = cfg["续启抖动毫秒"]
        间隔 = cfg["扫描轮询间隔毫秒"] / 1000.0
        最长 = cfg["扫描收口最长毫秒"] / 1000.0

        for i in range(轮数):
            try:
                主 = 台.新克隆入口(快照)  # 新克隆入口（分键）
                克, 键 = 主["克隆号"], 主["续凭号"]
                barrier = threading.Barrier(2)
                结果: dict = {}

                def 扫描工() -> None:
                    cc = 打开连接(p)
                    tt = 作废台(cc, 超时毫秒=阈值, 建表=False)
                    try:
                        barrier.wait()
                        起 = time.monotonic()
                        while time.monotonic() - 起 < 最长:
                            tt.扫一轮()
                            row = cc.execute("SELECT 回执号 FROM 作废回执表 WHERE 克隆号=?", (克,)).fetchone()
                            if row and str(row["回执号"]).startswith(回执前缀 + "-"):
                                结果["废回"] = row["回执号"]
                                return
                            time.sleep(间隔)
                        结果["废回"] = None
                    finally:
                        cc.close()

                def 续启工() -> None:
                    cc = 打开连接(p)
                    tt = 作废台(cc, 超时毫秒=阈值, 建表=False)
                    try:
                        barrier.wait()
                        j = rng.randint(int(抖动区间[0]), int(抖动区间[1])) / 1000.0
                        if j:
                            time.sleep(j)
                        结果["续启"] = tt.旧克隆续启(克, 键)
                    finally:
                        cc.close()

                time.sleep(等前)  # 让克隆龄逼近 80ms 归零边界，再释放双线程对撞
                ts = threading.Thread(target=扫描工, name=f"扫描-{i}")
                tr = threading.Thread(target=续启工, name=f"续启-{i}")
                ts.start(); tr.start()
                ts.join(最长 + 3); tr.join(10)
                袋.检查(not ts.is_alive() and not tr.is_alive(), f"轮{i:02d} 双线程均收口")

                vc = 打开连接(p)
                try:
                    vt = 作废台(vc, 超时毫秒=阈值, 建表=False)
                    rr = vc.execute("SELECT * FROM 作废回执表 WHERE 克隆号=?", (克,)).fetchone()
                    袋.检查(rr is not None and vt.回执完整(rr), f"轮{i:02d} {克} 收口必有完整废回回执")
                    oo = vc.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克,)).fetchone()
                    袋.检查(oo is not None and oo["占用态"] == "已清", f"轮{i:02d} {克} 占用列已清")
                    vr = vt.旧克隆续启(克, 键)
                    袋.检查(vr["态"] == "红" and vr["错码"] == 错码_已作废
                            and rr is not None and vr["废回号"] == rr["回执号"],
                            f"轮{i:02d} 收口后旧续启必红且回显本轮废回（实际 {vr['态']}/{vr.get('错码')}）")
                    当场 = 结果.get("续启") or {}
                    if 当场.get("态") == "绿":
                        绿当场 += 1
                    print(f"      轮{i:02d} 同屏：{克} | {rr['回执号'] if rr else '—'} | "
                          f"当场续启={当场.get('态','无')}/{当场.get('错码') or '存活续租'} | 收口续启=红")
                finally:
                    vc.close()
            except Exception as e:  # noqa: BLE001
                袋.检查(False, f"轮{i:02d} 对撞异常：{type(e).__name__}: {e}")

        print(f"    对撞当场续启绿 {绿当场} 次（仅可能发生在归零前合法存活续租；"
              f"每轮作废提交后收口续启全部红）")

        # ---- 归零瞬间对撞：截止已过才释放双线程，续启当场必须红（真正的锁竞争）----
        print(f"    -- 归零瞬间对撞 {边界轮数} 轮：克隆满 {阈值}ms+{int(cfg.get('归零后额外等待毫秒', 20))}ms 后"
              f"同屏障释放扫描/续启线程 --")
        边界红当场 = 0
        for i in range(边界轮数):
            try:
                主 = 台.新克隆入口(快照)
                克, 键 = 主["克隆号"], 主["续凭号"]
                time.sleep(归零后等待)  # 截止（建克隆时刻 +80ms）确已越过
                barrier = threading.Barrier(2)
                结果: dict = {}

                def 边界扫描工() -> None:
                    cc = 打开连接(p)
                    tt = 作废台(cc, 超时毫秒=阈值, 建表=False)
                    try:
                        barrier.wait()
                        for _ in range(60):
                            tt.扫一轮()
                            row = cc.execute("SELECT 回执号 FROM 作废回执表 WHERE 克隆号=?", (克,)).fetchone()
                            if row and str(row["回执号"]).startswith(回执前缀 + "-"):
                                结果["废回"] = row["回执号"]
                                return
                            time.sleep(0.002)
                        结果["废回"] = None
                    finally:
                        cc.close()

                def 边界续启工() -> None:
                    cc = 打开连接(p)
                    tt = 作废台(cc, 超时毫秒=阈值, 建表=False)
                    try:
                        barrier.wait()
                        结果["续启"] = tt.旧克隆续启(克, 键)
                    finally:
                        cc.close()

                ts = threading.Thread(target=边界扫描工, name=f"边界扫描-{i}")
                tr = threading.Thread(target=边界续启工, name=f"边界续启-{i}")
                ts.start(); tr.start()
                ts.join(5); tr.join(5)
                当场 = 结果.get("续启") or {}
                if 当场.get("态") == "红":
                    边界红当场 += 1
                袋.检查(当场.get("态") == "红" and 当场.get("错码") in (错码_到期, 错码_已作废),
                        f"归零轮{i:02d} 对撞败方续启当场必红（锁先归续启则 {错码_到期}，"
                        f"扫描先落账则 {错码_已作废}；实际 {当场.get('态')}/{当场.get('错码')}）")
                vc = 打开连接(p)
                try:
                    vt = 作废台(vc, 超时毫秒=阈值, 建表=False)
                    rr = vc.execute("SELECT * FROM 作废回执表 WHERE 克隆号=?", (克,)).fetchone()
                    oo = vc.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克,)).fetchone()
                    袋.检查(rr is not None and vt.回执完整(rr) and oo["占用态"] == "已清",
                            f"归零轮{i:02d} 收口：完整废回 + 占用已清")
                    vr = vt.旧克隆续启(克, 键)
                    袋.检查(vr["态"] == "红" and vr["错码"] == 错码_已作废 and vr["废回号"] == rr["回执号"],
                            f"归零轮{i:02d} 收口续启红且回显废回 {rr['回执号'] if rr else '—'}")
                    print(f"      归零轮{i:02d}：{克} | {rr['回执号'] if rr else '—'} | "
                          f"当场={当场.get('错码')} | 收口=红/{vr.get('错码')}")
                finally:
                    vc.close()
            except Exception as e:  # noqa: BLE001
                袋.检查(False, f"归零轮{i:02d} 对撞异常：{type(e).__name__}: {e}")
        袋.检查(边界红当场 == 边界轮数, f"归零瞬间 {边界轮数} 轮续启当场全红（{边界红当场}/{边界轮数}）——败方不得无回执续绿")

        # 联调收口第二步：新克隆入口必须绿
        新 = 台.新克隆入口(快照)
        袋.检查(新["态"] == "绿" and 新["克隆号"] != 主["克隆号"],
                f"联调收口：先作废后续启红，再新克隆绿（新号 {新['克隆号']}）")
        核 = 台.作废核()
        袋.检查(核["核对位"] == "通过" and 核["影卷核"]["核对位"] == "通过",
                f"同批核证通过（克隆册/快照簿引用列/影卷核；核位={核['核对位']}，主核={核['影卷核']['核对位']}）")
        打印同屏(台, "正袋B 收口同屏（对撞轮 + 新克隆）")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 跑正袋(轮数: int) -> bool:
    print("\n" + "=" * 78)
    print("【正袋】权威回执正路径：夹具 ok 生命周期 + 扫描/续启线程对撞 + 先红后绿收口")
    print("=" * 78)
    袋 = 核验袋("正袋")
    try:
        阈值 = int(载夹具("clone_void_race")["头"]["超时毫秒"])
        正袋_ok夹具真实归零(袋, 阈值)
        正袋_线程对撞与收口(袋, 轮数)
    except Exception as e:  # noqa: BLE001
        袋.检查(False, f"正袋发生未捕获异常：{type(e).__name__}: {e}")
    return 袋.摘要()


# ---------------------------------------------------------------- 负袋

def 负袋_leak(袋: 核验袋) -> None:
    print("\n── 负袋 1：clone_void_leak 回执空泄漏（旧闸复现绿，新闸全红）──")
    d, p = 临时库("cowvoid-neg-leak-")
    c = 打开连接(p)
    try:
        fx = 载夹具("clone_void_leak")
        台 = 从夹具建台(c, fx)
        核 = 台.拉起核对()
        空点 = [x for x in 核["检查点"] if x["核对点"] == 错码_回执空]
        袋.检查(len(空点) >= 2, f"拉起核对登记 {len(空点)} 个『作废回执空』点")

        # 对照：题目所述旧缺陷闸——只看克隆册行/占用键，不核回执表。
        def 旧闸(克: str, 键: str) -> str:
            k = c.execute("SELECT 克隆号 FROM 克隆册 WHERE 克隆号=?", (克,)).fetchone()
            o = c.execute("SELECT 续凭号, 占用态 FROM 克隆占用 WHERE 克隆号=?", (克,)).fetchone()
            return "绿" if k and o and o["续凭号"] == 键 else "红"

        旧判 = 旧闸("克-LEAK-01", "续凭-LEAK-01-KEY")
        print(f"    {黄}对照旧闸（不核回执）在 clone_void_leak 上判：{旧判} —— 复现『回执栏空旧续偶发绿』缺陷{复位}")
        袋.检查(旧判 == "绿", "对照实验确认：朴素旧闸在无回执泄漏态会放绿（证明本夹具有效、新闸不是空转）")

        for 克, 键 in [("克-LEAK-01", "续凭-LEAK-01-KEY"), ("克-LEAK-02", "续凭-LEAK-02-KEY")]:
            r = 台.旧克隆续启(克, 键)
            袋.检查(r["态"] == "红" and r["错码"] == 错码_回执空, f"新闸 {克} 旧续启红/作废回执空（实际 {r['态']}/{r['错码']}）")
        keys = [(k["克隆号"], k["续凭号"]) for k in fx["续启冲击"]["每键"]]
        并发续启(p, keys, int(fx["续启冲击"]["次数"]), int(fx["续启冲击"]["并发"]),
                 袋, "leak重放", 期望码=错码_回执空)
        打印同屏(台, "clone_void_leak")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 负袋_半写(袋: 核验袋) -> None:
    print("\n── 负袋 2：clone_void_halfwrite 回执半写拉起（禁假有效、占用须清、续启不假绿）──")
    d, p = 临时库("cowvoid-neg-half-")
    c = 打开连接(p)
    try:
        台 = 从夹具建台(c, 载夹具("clone_void_halfwrite"))
        rep = 台.拉起核对()
        袋.检查(rep["半写回执数"] == 3 and rep["完整回执数"] == 0,
                f"识别 3 条半写、0 条完整（实际半写={rep['半写回执数']} 完整={rep['完整回执数']}）")
        h2 = c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号='克-HALF-02'").fetchone()
        袋.检查(h2["占用态"] == "已清", "半写拉起后 克-HALF-02 占用列须已清")
        期望 = {
            "克-HALF-01": ("续凭-HALF-01-KEY", 错码_半写),
            "克-HALF-02": ("续凭-HALF-02-KEY", 错码_半写),
            "克-HALF-03": ("续凭-HALF-03-KEY", 错码_回执空),
        }
        for 克, (键, 码) in 期望.items():
            r = 台.旧克隆续启(克, 键)
            袋.检查(r["态"] == "红" and r["错码"] == 码, f"{克} 半写态续启红/{码}（实际 {r['态']}/{r['错码']}）")
        try:
            台.核回执归属("克-HALF-01", "废回-半写-H01-0001")
            袋.检查(False, "半写回执不得通过归属核验")
        except 作废异常 as e:
            袋.检查(e.错码 == 错码_半写, f"半写回执核验拒绝（{e.错码}）")
        打印同屏(台, "clone_void_halfwrite")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 负袋_续启泄漏冲击(袋: 核验袋) -> None:
    print("\n── 负袋 3：clone_void_resume_leak 作废后旧键高频重放 + 废回号冒充续凭 ──")
    d, p = 临时库("cowvoid-neg-rl-")
    c = 打开连接(p)
    try:
        fx = 载夹具("clone_void_resume_leak")
        台 = 从夹具建台(c, fx)
        台.拉起核对()
        重放 = [(k["克隆号"], k["续凭号"]) for k in fx["续启冲击"]["重放键"]]
        并发续启(p, 重放, int(fx["续启冲击"]["次数"]), int(fx["续启冲击"]["并发"]),
                 袋, "作废后旧键重放", 期望码=错码_已作废)
        for 尝 in fx["续启冲击"]["号段混淆尝试"]:
            r = 台.旧克隆续启(尝["克隆号"], 尝["续凭号"])
            允许 = 尝["期望"]["允许错码"]
            袋.检查(r["态"] == "红" and r.get("错码") in 允许,
                    f"废回号充当续凭被拒（{尝['克隆号']} -> {r['态']}/{r.get('错码')}，允许 {允许}）")
        屏 = {r["克隆号"]: r for r in 台.同屏册()}
        袋.检查(屏["克-RL-01"]["废回号"] == "废回-RL-01-A1" and 屏["克-RL-02"]["废回号"] == "废回-RL-02-A2",
                "废回号与克隆号同屏且按克隆号回翻正确")
        打印同屏(台, "clone_void_resume_leak")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 负袋_邻串(袋: 核验袋) -> None:
    print("\n── 负袋 4：clone_void_neighbor_cross 邻克隆回执禁串 ──")
    d, p = 临时库("cowvoid-neg-nb-")
    c = 打开连接(p)
    try:
        台 = 从夹具建台(c, 载夹具("clone_void_neighbor_cross"))
        台.拉起核对()
        b = 台.旧克隆续启("克-NEIB", "续凭-NEIB-KEY")
        袋.检查(b["态"] == "绿", f"存活邻克隆乙不受甲回执影响，续启绿（实际 {b['态']}/{b.get('错码')}）")
        try:
            台.核回执归属("克-NEIB", "废回-NEIA-0001")
            袋.检查(False, "甲回执核乙必须抛邻克隆回执禁串")
        except 作废异常 as e:
            袋.检查(e.错码 == 错码_邻串, f"跨克隆回执核验拒绝（{e.错码}）")
        c.execute("UPDATE 克隆占用 SET 截止单调=0 WHERE 克隆号='克-NEIB'")
        c.commit()
        扫 = 台.扫一轮()
        乙废 = [x for x in 扫["作废"] if x.get("克隆号") == "克-NEIB"]
        袋.检查(len(乙废) == 1 and str(乙废[0]["废回号"]).startswith(回执前缀 + "-"), "乙归零扫描取得自己的废回")
        if 乙废:
            乙号 = 乙废[0]["废回号"]
            袋.检查(乙号 != "废回-NEIA-0001", "乙废回号独立，不串甲")
            r = 台.旧克隆续启("克-NEIB", "续凭-NEIB-KEY")
            袋.检查(r["态"] == "红" and r["废回号"] == 乙号, f"乙续启红且回显乙自己废回（{r.get('废回号')}）")
        打印同屏(台, "clone_void_neighbor_cross")
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def 跑负袋() -> bool:
    print("\n" + "=" * 78)
    print("【负袋】四类坏夹具：回执空泄漏 / 半写 / 旧键续启泄漏冲击 / 邻克隆回执串")
    print("=" * 78)
    袋 = 核验袋("负袋")
    for  fn in (负袋_leak, 负袋_半写, 负袋_续启泄漏冲击, 负袋_邻串):
        try:
            fn(袋)
        except Exception as e:  # noqa: BLE001
            袋.检查(False, f"{fn.__name__} 未捕获异常：{type(e).__name__}: {e}")
    return 袋.摘要()


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="克隆超时作废：扫描/续启对撞与正负两袋贯通")
    ap.add_argument("--轮数", type=int, default=0, help="正袋 B 对撞轮数（0=取 clone_void_race 配置 24）")
    ap.add_argument("--袋", choices=["全", "正", "负"], default="全", help="跑哪一袋")
    args = ap.parse_args(argv)

    print("Cowbay · 克隆超时作废 · 扫描续启对撞")
    print(f"仓库根：{ROOT}；Python：{sys.version.split()[0]}；阈值契约：夹具头 超时毫秒=80")
    结果 = []
    if args.袋 in ("全", "正"):
        结果.append(跑正袋(args.轮数))
    if args.袋 in ("全", "负"):
        结果.append(跑负袋())

    print("\n" + "=" * 78)
    if all(结果):
        print(f"{绿}结论：全部通过 —— 作废必有废回（克隆号/作废时/回执号）且占用已清；"
              f"作废后续启必红；新克隆可绿；对撞败方无回执不续绿；邻回执不串；号段不混。{复位}")
        return 0
    print(f"{红}结论：存在失败袋，请查看上方 ✗ 项。{复位}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
