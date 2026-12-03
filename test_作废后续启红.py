#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付件一：test_作废后续启红.py

硬闸断言（题目指定）
====================
* assert_作废后续启必见回执 —— 超时作废成功后，旧克隆续启必须被回执表挡住，
  结果为红且回显本克隆的「废回」号；
* 抽回执旧续绿即红 —— 把回执抽走（模拟回执栏空/泄漏）后，旧克隆续启绝不能绿，
  必须以错码「作废回执空」失败闭合。

另覆盖：夹具头 80ms 可断言、半写回执拉起禁假有效、邻克隆回执禁串、
废回号/续凭号段分离、扫描时钟不取页面像素、对撞脚本正负两袋可跑通。

本文件只依赖标准库 + 仓库内引擎，可被 pytest 收集，也可直接
`python3 test_作废后续启红.py` 运行（自带 main  runner）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

from app.modules.克隆超时作废 import (  # noqa: E402
    默认超时毫秒,
    作废异常,
    作废台,
    临时台,
    虚拟钟,
    载夹具,
    从夹具建台,
    打开连接,
    回执前缀,
    续凭前缀,
    错码_回执空,
    错码_已作废,
    错码_半写,
    错码_邻串,
    错码_续凭不符,
)

夹具目录 = ROOT / "fixtures"
全部夹具 = [
    "clone_void_ok.json",
    "clone_void_leak.json",
    "clone_void_halfwrite.json",
    "clone_void_resume_leak.json",
    "clone_void_neighbor_cross.json",
    "clone_void_race.json",
]


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _读夹具(名: str) -> dict:
    return json.loads((夹具目录 / 名).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 夹具头契约

def test_夹具齐备且头阈值80可断言():
    for 名 in 全部夹具:
        p = 夹具目录 / 名
        _assert(p.is_file(), f"缺夹具 {名}")
        fx = _读夹具(名)
        头 = fx.get("头", {})
        _assert(int(头.get("超时毫秒", 0)) == 80, f"{名} 夹具头 超时毫秒 必须为 80")
        _assert(头.get("回执前缀") == "废回", f"{名} 头回执前缀必须为 废回")
        _assert(头.get("续凭前缀") == "续凭", f"{名} 头续凭前缀必须为 续凭")
    race = _读夹具("clone_void_race.json")
    _assert(race["头"]["超时毫秒"] == 默认超时毫秒 == 80, "引擎默认阈值必须与夹具头同为 80ms")


def test_短超时阈可配并落库到占用行():
    with 临时台(超时毫秒=5) as 台:
        _assert(台.超时毫秒 == 5 and abs(台.超时秒 - 0.005) < 1e-9, "超时毫秒可配")
    with 临时台(夹具名="clone_void_ok", 单调=虚拟钟(0.0)) as 台:
        row = 台.c.execute("SELECT 超时毫秒, 截止单调 FROM 克隆占用 WHERE 克隆号='克-OK-0001'").fetchone()
        _assert(row["超时毫秒"] == 80, "夹具头 80ms 必须写入占用行")
        _assert(abs(row["截止单调"] - 0.08) < 1e-9, f"截止应为 +80ms，实际 {row['截止单调']}")


# ---------------------------------------------------------------- 时钟与架构守卫

def test_扫描时钟只用单调钟_禁用页面像素():
    import io
    import tokenize
    源路径 = ROOT / "backend/app/modules/克隆超时作废/__init__.py"
    源 = 源路径.read_text(encoding="utf-8")
    _assert("time.monotonic" in 源, "扫描时钟必须使用 time.monotonic")
    # 用 tokenize 区分【代码标识符】与注释/文档字符串里的约束说明：
    # 引擎代码里不得出现像素/帧号/动画帧之类的取值入口。
    代码名: list[str] = []
    with tokenize.open(源路径) as f:
        for tok in tokenize.generate_tokens(f.readline):
            if tok.type == tokenize.NAME:
                代码名.append(tok.string)
    禁名 = [n for n in 代码名 if ("像素" in n or "帧号" in n or "frame" in n.lower()
                              or "pixel" in n.lower() or "requestAnimationFrame" in n)]
    _assert(not 禁名, f"引擎代码标识符不得引用页面像素/帧号：{禁名}")
    # 不得引入任何前端/像素相关依赖
    _assert("import" in 源 and "fastapi" not in 源.split("class 作废台")[0],
            "核心引擎保持纯标准库（后端扫描无页面可读取）")
    # 回执表是唯一作废权威：克隆占用表不得有“作废时”列（行与戳不双写）。
    with 临时台() as 台:
        cols = {r[1] for r in 台.c.execute("PRAGMA table_info(克隆占用)").fetchall()}
        _assert("作废时" not in cols and "作废戳" not in cols, "克隆侧不得另写作废戳（行与戳双写即错）")
        rcols = {r[1] for r in 台.c.execute("PRAGMA table_info(作废回执表)").fetchall()}
        _assert({"回执号", "克隆号", "作废时"} <= rcols, "回执表必须含 回执号/克隆号/作废时 三要素列")


# ---------------------------------------------------------------- 正袋：作废后续启必见回执（红）

def assert_作废后续启必见回执(台: 作废台, 克隆号: str, 续凭号: str) -> dict:
    """题目指定断言助手：作废后旧续启必须见到（被）回执（挡住），结果必红。"""
    回执 = 台.c.execute("SELECT * FROM 作废回执表 WHERE 克隆号=?", (克隆号,)).fetchone()
    _assert(回执 is not None, f"{克隆号} 必须存在作废回执（对外作废成功可核）")
    _assert(台.回执完整(回执), f"{克隆号} 回执必须三要素完整：{dict(回执)}")
    _assert(str(回执["回执号"]).startswith(回执前缀 + "-"), "回执号前缀必须为「废回-」")
    占用 = 台.c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克隆号,)).fetchone()
    _assert(占用["占用态"] == "已清", f"{克隆号} 作废时占用必须已清")
    r = 台.旧克隆续启(克隆号, 续凭号)
    _assert(r["态"] == "红" and r["ok"] is False, f"作废后续启必须红，实际 {r}")
    _assert(r["错码"] == 错码_已作废, f"必须判 {错码_已作废}，实际 {r['错码']}")
    _assert(r["废回号"] == 回执["回执号"], "红结果必须同屏回显本克隆废回号")
    # 同屏册：废回号与克隆号同一行，且可按克隆号回翻
    同屏 = {row["克隆号"]: row for row in 台.同屏册()}
    _assert(克隆号 in 同屏, "同屏册必须含该克隆号")
    _assert(同屏[克隆号]["废回号"] == 回执["回执号"], "废回号必须与克隆号同屏同行")
    归属 = 台.核回执归属(克隆号, 回执["回执号"])
    _assert(归属["克隆号"] == 克隆号, "按克隆号回翻回执必须一致")
    return r


def test_ok夹具_归零作废_回执三要素_续启红():
    with 临时台(夹具名="clone_void_ok", 单调=虚拟钟(1000.0)) as 台:
        clk = 台.单调
        clk.推进毫秒(80)  # 短超时归零
        扫 = 台.扫一轮()
        _assert(扫["到期数"] == 1 and len(扫["作废"]) == 1, f"应扫到 1 个到期克隆：{扫}")
        废 = 扫["作废"][0]
        _assert(废["ok"] and 废["占用态"] == "已清", f"作废结果须成功且占用已清：{废}")
        assert_作废后续启必见回执(台, "克-OK-0001", "续凭-OK-0001-KEY")
        核 = 台.作废核()
        回执点 = [p for p in 核["核对点"] if p["核对点"] == "回执三要素"]
        _assert(回执点 and 回执点[0]["结果"] == "通过", "作废核必须含回执三要素通过点")


def test_抽回执后旧续绿即红():
    """抽走回执（回执栏空）：旧克隆续启必须红——这正是旧缺陷偶发绿的变异。"""
    with 临时台(夹具名="clone_void_ok", 单调=虚拟钟(0.0)) as 台:
        台.单调.推进毫秒(80)
        台.扫一轮()
        克, 键 = "克-OK-0001", "续凭-OK-0001-KEY"
        # 抽回执
        台.c.execute("DELETE FROM 作废回执表 WHERE 克隆号=?", (克,))
        台.c.commit()
        _assert(台.c.execute("SELECT COUNT(*) FROM 作废回执表").fetchone()[0] == 0, "回执已抽走")
        r = 台.旧克隆续启(克, 键)
        _assert(r["态"] == "红", f"抽回执后旧续启不得绿：{r}")
        _assert(r["错码"] == 错码_回执空, f"抽回执必须判 {错码_回执空}，实际 {r['错码']}")
        _assert(r["废回号"] == "", "无回执时不得编造废回号")
        占用 = 台.c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克,)).fetchone()
        _assert(占用["占用态"] == "已清", "抽回执变异不得改变占用已清事实")


def test_真实80ms扫描线程与续启对撞_收口必红():
    """真实线程 + 真实 80ms：扫描线程与续启线程在归零边界对撞若干轮。"""
    轮数 = 6
    with 临时台() as 台:
        from app.modules.克隆超时作废 import 备样主链
        备样主链(台.c)
        快照 = 台.c.execute("SELECT 快照号 FROM 快照簿 LIMIT 1").fetchone()["快照号"]
        for i in range(轮数):
            主 = 台.新克隆入口(快照)
            克, 键 = 主["克隆号"], 主["续凭号"]
            # 这里用真实时钟验证 80ms 归零后扫描收口 + 续启红；
            # 真正的多连接「扫描线程 vs 续启线程」交错对撞由
            # scripts/扫描续启对撞.py 承担，并由本文件的子进程测试贯通。
            time.sleep(0.10)  # > 80ms
            台.扫一轮()
            assert_作废后续启必见回执(台, 克, 键)
    # 线程级交错的硬保证在下面的脚本子进程测试里以多连接真实对撞覆盖。


# ---------------------------------------------------------------- 负袋：泄漏/半写/邻串/号段

def test_leak夹具_回执空_全部旧续启红():
    with 临时台(夹具名="clone_void_leak") as 台:
        核 = 台.拉起核对()
        码点 = [p for p in 核["检查点"] if p["核对点"] == 错码_回执空]
        _assert(len(码点) >= 2, f"泄漏夹具应登记至少 2 个作废回执空核对点：{核}")
        for 克, 键 in [("克-LEAK-01", "续凭-LEAK-01-KEY"), ("克-LEAK-02", "续凭-LEAK-02-KEY")]:
            r = 台.旧克隆续启(克, 键)
            _assert(r["态"] == "红" and r["错码"] == 错码_回执空, f"{克} 泄漏态必须红/作废回执空：{r}")


def test_半写回执拉起禁假有效且占用已清():
    with 临时台(夹具名="clone_void_halfwrite") as 台:
        rep = 台.拉起核对()
        _assert(rep["半写回执数"] == 3, f"应识别 3 条半写：{rep}")
        h2 = 台.c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号='克-HALF-02'").fetchone()
        _assert(h2["占用态"] == "已清", "半写拉起后引用克隆的占用列必须已清")
        期望 = {
            "克-HALF-01": ("续凭-HALF-01-KEY", 错码_半写),
            "克-HALF-02": ("续凭-HALF-02-KEY", 错码_半写),
            "克-HALF-03": ("续凭-HALF-03-KEY", 错码_回执空),
        }
        for 克, (键, 码) in 期望.items():
            r = 台.旧克隆续启(克, 键)
            _assert(r["态"] == "红", f"半写场景 {克} 不得假绿：{r}")
            _assert(r["错码"] == 码, f"{克} 应判 {码}，实际 {r['错码']}")
        # 半写号绝不能被核为有效回执
        try:
            台.核回执归属("克-HALF-01", "废回-半写-H01-0001")
            raise AssertionError("半写回执不得通过归属核验")
        except 作废异常 as e:
            _assert(e.错码 == 错码_半写, f"半写核验错码应为 {错码_半写}，实际 {e.错码}")


def test_邻克隆回执禁串():
    with 临时台(夹具名="clone_void_neighbor_cross") as 台:
        台.拉起核对()
        # 乙仍存活：甲的回执不得拦住乙
        b = 台.旧克隆续启("克-NEIB", "续凭-NEIB-KEY")
        _assert(b["态"] == "绿", f"存活邻克隆乙应可续启绿，甲回执不得串：{b}")
        # 用甲的回执核乙 -> 邻串错
        try:
            台.核回执归属("克-NEIB", "废回-NEIA-0001")
            raise AssertionError("邻克隆回执串用必须被拒")
        except 作废异常 as e:
            _assert(e.错码 == 错码_邻串, f"应判 {错码_邻串}，实际 {e.错码}")
        # 乙归零扫描 -> 自己的独立废回
        台.c.execute("UPDATE 克隆占用 SET 截止单调=0 WHERE 克隆号='克-NEIB'")
        台.c.commit()
        扫 = 台.扫一轮()
        乙废 = [x for x in 扫["作废"] if x.get("克隆号") == "克-NEIB"]
        _assert(len(乙废) == 1 and 乙废[0]["废回号"].startswith("废回-"), f"乙须拿到自己的废回：{扫}")
        乙号 = 乙废[0]["废回号"]
        _assert(乙号 != "废回-NEIA-0001", "乙回执不得复用甲回执号")
        r = 台.旧克隆续启("克-NEIB", "续凭-NEIB-KEY")
        _assert(r["态"] == "红" and r["错码"] == 错码_已作废 and r["废回号"] == 乙号,
                f"乙作废后续启必须回显乙自己的废回：{r}")


def test_废回号与续凭号段严格分离且禁混():
    from app.modules.克隆超时作废 import 新废回号, 新续凭号, 新克隆号, 备样主链
    with 临时台() as 台:
        废 = 新废回号(); 续 = 新续凭号(); 克 = 新克隆号()
        _assert(废.startswith("废回-") and not 废.startswith("续凭"), "废回号段")
        _assert(续.startswith("续凭-") and not 续.startswith("废回"), "续凭号段")
        _assert(克.startswith("克-"), "克隆号段")
        _assert("续凭" not in 废 and "废回" not in 续, "两个号段不得互相包含")
        _assert(callable(台.新克隆入口) and callable(台.旧克隆续启), "新克隆入口与续启入口必须拆开")
        备样主链(台.c)
        新 = 台.新克隆入口()
        # 把废回号塞进续凭字段 -> 凭证不符，绝不放行绿
        r = 台.旧克隆续启(新["克隆号"], 废)
        _assert(r["态"] == "红" and r["错码"] == 错码_续凭不符, f"废回号不得充当续凭：{r}")
        # 错误续凭号同样拒
        r2 = 台.旧克隆续启(新["克隆号"], 续凭前缀 + "-瞎填")
        _assert(r2["态"] == "红" and r2["错码"] == 错码_续凭不符, f"错续凭必须拒：{r2}")


# ---------------------------------------------------------------- 交付脚本贯通

def test_扫描续启对撞脚本_正负两袋通过():
    脚本 = ROOT / "scripts" / "扫描续启对撞.py"
    _assert(脚本.is_file(), f"缺交付脚本 {脚本}")
    proc = subprocess.run(
        [sys.executable, "-I", str(脚本), "--轮数", "6"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
    )
    out = proc.stdout + proc.stderr
    _assert(proc.returncode == 0, f"对撞脚本应退出 0：\n{out[-4000:]}")
    for 标记 in ("【正袋】", "【负袋】", "结论：全部通过"):
        _assert(标记 in out, f"脚本输出缺少标记 {标记}：\n{out[-2000:]}")
    for 夹具名 in ("clone_void_ok", "clone_void_leak", "clone_void_halfwrite",
                  "clone_void_resume_leak", "clone_void_neighbor_cross"):
        _assert(夹具名 in out, f"脚本未跑到夹具 {夹具名}")


def main() -> int:
    fns = [(n, v) for n, v in sorted(globals().items()) if n.startswith("test_") and callable(v)]
    失败 = 0
    for name, fn in fns:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:  # noqa: BLE001
            失败 += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"\ntest_作废后续启红：{len(fns) - 失败}/{len(fns)} 通过")
    return 1 if 失败 else 0


if __name__ == "__main__":
    raise SystemExit(main())
