"""克隆超时作废 —— 扫描器侧权威回执（本任务唯一贯彻的架构）。

架构裁决（二选一只贯彻一种）
----------------------------
作废回执的权威跟【扫描器侧】：超时扫描在 *同一个即时事务* 内完成
  1. 占用列清账（克隆占用.占用态 -> 已清）；
  2. 作废回执落账（作废回执表，回执号前缀「废回」，含克隆号/作废时/回执号）。
续启闸只认作废回执表里的 *完整* 回执 + 克隆占用键态，不在克隆到期侧
另写作废时间戳——**行与戳不双写**，克隆侧只保留租约截止单调钟（扫描用），
它不是作废权威。

硬闸
----
* 超时作废对外成功 => 必能核到三要素齐全的作废回执（克隆号、作废时、回执号）
  且占用已清；否则该次作废不算成功。
* 旧克隆续启：有完整回执 -> 红（克隆已作废，回显废回号）；
  回执缺失/半写而占用已清 -> 红（错码「作废回执空」/「作废回执半写」），
  绝不假绿。
* 半写回执拉起（载入夹具/重启核对）不得被当作有效回执；引用得到克隆号的
  半写行强制把占用列清干净（失败闭合），续启依旧红。
* 邻克隆回执按克隆号严格归属，串用即「邻克隆回执禁串」。
* 号段隔离：废回号 ``废回-*`` 与续凭号 ``续凭-*`` 分命名空间，互不混段。
* 扫描时钟只用注入时钟或 ``time.monotonic`` 真实单调钟；后端无页面像素，
  严禁用页面倒计时帧号/像素当扫描时钟，倒计时帧号也禁止入库冒充回执。
* 扫描与续启在 ``BEGIN IMMEDIATE`` 串行化下对撞：败方要么读到完整回执
  变红，要么在锁外……不，所有判定都在即时事务内，败方不可能无回执续绿。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from app.modules import 影卷栈

# ---------------------------------------------------------------- 号段与错码

回执前缀 = "废回"          # 作废回执号段
续凭前缀 = "续凭"          # 旧克隆续启凭证号段（与废回号严格分离）
克隆前缀 = "克"            # 克隆号段（新克隆入口产生）

入口_新克隆 = "新克隆入口"
入口_旧续启 = "旧克隆续启"

错码_回执空 = "作废回执空"
错码_已作废 = "克隆已作废"
错码_半写 = "作废回执半写"
错码_邻串 = "邻克隆回执禁串"
错码_续凭不符 = "续凭号不符"
错码_到期 = "占用已到期"
错码_无克隆 = "克隆不存在"

默认超时毫秒 = 80          # seed：短超时可测 80ms；夹具头可覆盖
扫描时钟来源 = "time.monotonic（真实单调钟；禁止页面倒计时像素/帧号）"


class 作废异常(Exception):
    """硬闸异常：带稳定错码，路由层映射 400。"""

    def __init__(self, 错码: str, 详情: str = ""):
        super().__init__(f"{错码}：{详情}" if 详情 else 错码)
        self.错码 = 错码
        self.详情 = 详情


# ---------------------------------------------------------------- 号与钟

def 新废回号() -> str:
    return f"{回执前缀}-{uuid.uuid4().hex[:12]}"


def 新续凭号() -> str:
    return f"{续凭前缀}-{uuid.uuid4().hex[:12]}"


def 新克隆号() -> str:
    return f"{克隆前缀}-{uuid.uuid4().hex[:10]}"


def 新卷号() -> str:
    return f"克卷-{uuid.uuid4().hex[:8]}"


def 此刻() -> str:
    """墙钟作废时刻（UTC ISO 毫秒）。只写在作废回执表一处。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class 虚拟钟:
    """确定性测试钟：单位秒，可手动推进。生产路径默认用 time.monotonic。"""

    def __init__(self, 起点: float = 1000.0):
        self.t = float(起点)

    def __call__(self) -> float:
        return self.t

    def 推进毫秒(self, 毫秒: int) -> float:
        self.t += 毫秒 / 1000.0
        return self.t


def 夹具目录() -> Path:
    env = os.environ.get("预置目录")
    if env:
        return Path(env)
    # 本文件：<repo>/backend/app/modules/克隆超时作废/__init__.py
    return Path(__file__).resolve().parents[4] / "fixtures"


def 夹具路径(名: str) -> Path:
    p = Path(名)
    if p.is_file():
        return p
    if p.suffix != ".json":
        p = 夹具目录() / f"{名}.json"
    else:
        p = 夹具目录() / p.name
    return p


def 载夹具(名: str) -> dict:
    with open(夹具路径(名), encoding="utf-8") as f:
        return json.load(f)


def 打开连接(路径: str | Path) -> sqlite3.Connection:
    c = sqlite3.connect(str(路径), timeout=5.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA busy_timeout = 5000")
    try:
        c.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        pass
    return c


@contextmanager
def 即时事务(c: sqlite3.Connection):
    """BEGIN IMMEDIATE：把扫描作废与续启判定串行化，消灭 check-then-act 交错。"""
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
    except Exception:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    else:
        c.execute("COMMIT")


@contextmanager
def 临时台(夹具名: Optional[str] = None, 超时毫秒: int = 默认超时毫秒, 单调: Optional[Callable[[], float]] = None):
    """测试/脚本用：独立临时库 + 作废台；可直接载入夹具。"""
    d = tempfile.mkdtemp(prefix="cowvoid-")
    c = 打开连接(Path(d) / "影卷.db")
    try:
        if 夹具名:
            fx = 载夹具(夹具名)
            台 = 从夹具建台(c, fx, 单调=单调)
        else:
            台 = 作废台(c, 超时毫秒=超时毫秒, 单调=单调)
        yield 台
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- 建表

DDL = """
CREATE TABLE IF NOT EXISTS 克隆占用 (
  克隆号 TEXT PRIMARY KEY,
  来源入口 TEXT NOT NULL DEFAULT '新克隆入口',
  占用态 TEXT NOT NULL DEFAULT '占用中',
  续凭号 TEXT NOT NULL UNIQUE,
  起时 TEXT NOT NULL,
  截止单调 REAL NOT NULL,
  超时毫秒 INTEGER NOT NULL DEFAULT 80,
  来源快照 TEXT NOT NULL DEFAULT '',
  卷号 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 作废回执表 (
  回执号 TEXT PRIMARY KEY,
  克隆号 TEXT NOT NULL UNIQUE,
  作废时 TEXT NOT NULL,
  作废单调 REAL NOT NULL DEFAULT 0,
  写入态 TEXT NOT NULL DEFAULT '完整',
  来源夹具 TEXT NOT NULL DEFAULT '',
  备注 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 续启记录 (
  序 INTEGER PRIMARY KEY AUTOINCREMENT,
  克隆号 TEXT NOT NULL,
  续凭号 TEXT NOT NULL DEFAULT '',
  结果态 TEXT NOT NULL,
  错码 TEXT NOT NULL DEFAULT '',
  废回号 TEXT NOT NULL DEFAULT '',
  时刻 TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS 克隆作废同屏 AS
SELECT k.克隆号 AS 克隆号,
       k.卷号 AS 卷号,
       k.来源快照 AS 来源快照,
       k.启时 AS 启时,
       COALESCE(o.占用态, '无占用行') AS 占用态,
       COALESCE(o.续凭号, '') AS 续凭号,
       COALESCE(o.超时毫秒, 80) AS 超时毫秒,
       COALESCE(r.回执号, '') AS 废回号,
       COALESCE(r.作废时, '') AS 作废时,
       COALESCE(r.写入态, '') AS 回执态
FROM 克隆册 k
LEFT JOIN 克隆占用 o ON o.克隆号 = k.克隆号
LEFT JOIN 作废回执表 r ON r.克隆号 = k.克隆号;
"""


class 作废台:
    """克隆超时作废的全部权威行为都在这个类里；线程各持连接与台实例。"""

    def __init__(
        self,
        c: sqlite3.Connection,
        超时毫秒: int = 默认超时毫秒,
        单调: Optional[Callable[[], float]] = None,
        时刻钟: Optional[Callable[[], str]] = None,
        建表: bool = True,
    ):
        self.c = c
        self.超时毫秒 = int(超时毫秒)
        self.超时秒 = self.超时毫秒 / 1000.0
        # 扫描时钟：默认真实单调钟；测试可注入虚拟钟。绝不接页面像素/帧号。
        self.单调: Callable[[], float] = 单调 or time.monotonic
        self.时刻钟: Callable[[], str] = 时刻钟 or 此刻
        if 建表:
            self.初始化()

    def 初始化(self) -> None:
        # 主链表（卷册/快照簿/克隆册/…）由主链模块建；同批核证依赖它们。
        影卷栈.初始化(self.c)
        self.c.executescript(DDL)
        self.c.commit()

    # ------------------------------------------------------------ 回执校验

    @staticmethod
    def 回执完整(r) -> bool:
        """完整回执三要素 + 号段 + 写入态；半写/残缺一律 False（禁假有效）。"""
        if r is None:
            return False
        号 = str(r["回执号"] or "")
        克 = str(r["克隆号"] or "")
        时 = str(r["作废时"] or "")
        return (
            r["写入态"] == "完整"
            and 号.startswith(回执前缀 + "-")
            and len(号) > len(回执前缀) + 1
            and 克.startswith(克隆前缀)
            and bool(时)
            and 时 != ""
        )

    def _占用态(self, 克隆号: str) -> str:
        o = self.c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克隆号,)).fetchone()
        return o["占用态"] if o else "无占用行"

    def _记续启(self, 克隆号: str, 续凭号: str, 结果态: str, 错码: str, 废回号: str, 时刻: str) -> None:
        self.c.execute(
            "INSERT INTO 续启记录(克隆号,续凭号,结果态,错码,废回号,时刻) VALUES(?,?,?,?,?,?)",
            (克隆号, 续凭号 or "", 结果态, 错码 or "", 废回号 or "", 时刻),
        )

    @staticmethod
    def _红(错码: str, 克隆号: str, 废回号: str = "", 作废时: str = "", 占用态: str = "") -> dict:
        return {
            "ok": False,
            "态": "红",
            "入口": 入口_旧续启,
            "错码": 错码,
            "克隆号": 克隆号,
            "废回号": 废回号 or "",
            "作废时": 作废时 or "",
            "占用态": 占用态,
        }

    # ------------------------------------------------------------ 两个入口（分键）

    def 新克隆入口(self, 快照号: Optional[str] = None) -> dict:
        """新克隆入口：另起克隆号 + 新续凭号，独立键段；永远走主链建账。"""
        c = self.c
        if not 快照号:
            行 = c.execute(
                "SELECT 快照号 FROM 快照簿 WHERE 态 IN ('活','封印') ORDER BY 打时 DESC LIMIT 1"
            ).fetchone()
            if not 行:
                raise 作废异常(错码_无克隆, "无可用快照，先备样（演示快照）")
            快照号 = 行["快照号"]
        快 = c.execute("SELECT * FROM 快照簿 WHERE 快照号=?", (快照号,)).fetchone()
        if not 快:
            raise 作废异常(错码_无克隆, f"快照不存在：{快照号}")
        if 快["态"] == "作废":
            raise 作废异常(错码_无克隆, "作废快照不可克隆")

        ts = self.时刻钟()
        now = self.单调()
        克隆号 = 新克隆号()
        卷号 = 新卷号()
        续凭号 = 新续凭号()
        with 即时事务(c):
            c.execute(
                "INSERT INTO 卷册(卷号,名,态,父快照,入册时) VALUES(?,?,?,?,?)",
                (卷号, f"克隆自{快照号[-6:]}", "克隆", 快照号, ts),
            )
            c.execute(
                "INSERT INTO 克隆册(克隆号,卷号,来源快照,启时) VALUES(?,?,?,?)",
                (克隆号, 卷号, 快照号, ts),
            )
            c.execute("UPDATE 快照簿 SET 引用数=引用数+1 WHERE 快照号=?", (快照号,))
            c.execute(
                """INSERT INTO 克隆占用
                   (克隆号,来源入口,占用态,续凭号,起时,截止单调,超时毫秒,来源快照,卷号)
                   VALUES(?,?, '占用中', ?, ?, ?, ?, ?, ?)""",
                (克隆号, 入口_新克隆, 续凭号, ts, now + self.超时秒, self.超时毫秒, 快照号, 卷号),
            )
        return {
            "ok": True,
            "态": "绿",
            "入口": 入口_新克隆,
            "克隆号": 克隆号,
            "卷号": 卷号,
            "来源快照": 快照号,
            "续凭号": 续凭号,
            "废回号": "",
            "占用态": "占用中",
            "超时毫秒": self.超时毫秒,
            "截止单调": now + self.超时秒,
            "扫描时钟": 扫描时钟来源,
        }

    def 旧克隆续启(self, 克隆号: str, 续凭号: str) -> dict:
        """旧克隆续启入口：凭 (克隆号, 续凭号) 过闸。全部判定在 IMMEDIATE 事务内。"""
        c = self.c
        时刻 = self.时刻钟()
        with 即时事务(c):
            # 1) 扫描器侧权威回执（唯一作废权威）
            r = c.execute("SELECT * FROM 作废回执表 WHERE 克隆号=?", (克隆号,)).fetchone()
            if r is not None:
                if self.回执完整(r):
                    self._记续启(克隆号, 续凭号, "红", 错码_已作废, r["回执号"], 时刻)
                    return self._红(
                        错码_已作废, 克隆号, r["回执号"], r["作废时"],
                        self._占用态(克隆号),
                    )
                码 = 错码_半写
                self._记续启(克隆号, 续凭号, "红", 码, r["回执号"] or "", 时刻)
                return self._红(码, 克隆号, r["回执号"] or "", r["作废时"] or "", self._占用态(克隆号))

            # 2) 无回执：查占用键与凭证
            o = c.execute("SELECT * FROM 克隆占用 WHERE 克隆号=?", (克隆号,)).fetchone()
            if o is None:
                self._记续启(克隆号, 续凭号, "红", 错码_无克隆, "", 时刻)
                return self._红(错码_无克隆, 克隆号, "", "", "无占用行")
            if not 续凭号 or str(o["续凭号"]) != str(续凭号):
                self._记续启(克隆号, 续凭号, "红", 错码_续凭不符, "", 时刻)
                return self._红(错码_续凭不符, 克隆号, "", "", o["占用态"])
            if o["占用态"] == "已清":
                # 引用/占用已清却没有完整回执 = 泄漏态（clone_void_leak）。
                self._记续启(克隆号, 续凭号, "红", 错码_回执空, "", 时刻)
                return self._红(错码_回执空, 克隆号, "", "", "已清")
            now = self.单调()
            if now >= float(o["截止单调"]):
                # 已到归零边界、扫描尚未落账：续启同样失败闭合，不许抢绿。
                self._记续启(克隆号, 续凭号, "红", 错码_到期, "", 时刻)
                return self._红(错码_到期, 克隆号, "", "", "占用中")

            # 3) 存活且未到期：续启绿，滑动续租；条件更新兜底并发。
            新截止 = now + float(o["超时毫秒"]) / 1000.0 if o["超时毫秒"] else now + self.超时秒
            cur = c.execute(
                "UPDATE 克隆占用 SET 截止单调=? WHERE 克隆号=? AND 占用态='占用中'",
                (新截止, 克隆号),
            )
            if cur.rowcount != 1:
                self._记续启(克隆号, 续凭号, "红", 错码_回执空, "", 时刻)
                return self._红(错码_回执空, 克隆号, "", "", self._占用态(克隆号))
            self._记续启(克隆号, 续凭号, "绿", "", "", 时刻)
            return {
                "ok": True,
                "态": "绿",
                "入口": 入口_旧续启,
                "克隆号": 克隆号,
                "续凭号": 续凭号,
                "废回号": "",
                "占用态": "占用中",
                "截止单调": 新截止,
                "错码": "",
            }

    # ------------------------------------------------------------ 超时扫描（扫描器侧）

    def 扫一轮(self) -> dict:
        """扫一次到期克隆并逐个人事作废。到期判定只用单调钟，不看页面像素。"""
        now = self.单调()
        due = self.c.execute(
            "SELECT 克隆号 FROM 克隆占用 WHERE 占用态='占用中' AND 截止单调<=?",
            (now,),
        ).fetchall()
        作废 = []
        for row in due:
            try:
                作废.append(self.作废克隆(row["克隆号"], 原因="超时扫描"))
            except 作废异常 as e:
                作废.append({
                    "ok": False, "态": "扫描失败", "克隆号": row["克隆号"],
                    "错码": e.错码, "详情": e.详情,
                })
        return {"扫描时刻": self.时刻钟(), "单调时": now, "到期数": len(due), "作废": 作废}

    def 作废克隆(self, 克隆号: str, 原因: str = "超时扫描", 来源夹具: str = "") -> dict:
        """扫描器侧唯一作废出口：清占用 + 写回执在同一 IMMEDIATE 事务。"""
        c = self.c
        with 即时事务(c):
            o = c.execute("SELECT * FROM 克隆占用 WHERE 克隆号=?", (克隆号,)).fetchone()
            if o is None:
                raise 作废异常(错码_无克隆, f"克隆 {克隆号} 无占用行")
            r = c.execute("SELECT * FROM 作废回执表 WHERE 克隆号=?", (克隆号,)).fetchone()
            if r is not None:
                if self.回执完整(r):
                    return {
                        "ok": True, "态": "作废(幂等)", "克隆号": 克隆号,
                        "废回号": r["回执号"], "作废时": r["作废时"], "占用态": "已清",
                    }
                # 半写行是坏证据：不得补造权威、不得插第二条（克隆号 UNIQUE）。
                raise 作废异常(错码_半写, f"克隆 {克隆号} 存在半写回执 {r['回执号']}，禁假有效")
            if o["占用态"] == "已清":
                raise 作废异常(错码_回执空, f"克隆 {克隆号} 占用已清但无完整回执（泄漏态）")

            回执号 = 新废回号()
            ts = self.时刻钟()
            now = self.单调()
            c.execute("UPDATE 克隆占用 SET 占用态='已清' WHERE 克隆号=?", (克隆号,))
            c.execute(
                """INSERT INTO 作废回执表
                   (回执号,克隆号,作废时,作废单调,写入态,来源夹具,备注)
                   VALUES(?,?,?,?, '完整', ?, ?)""",
                (回执号, 克隆号, ts, now, 来源夹具, 原因),
            )
            return {
                "ok": True, "态": "作废", "克隆号": 克隆号,
                "废回号": 回执号, "作废时": ts, "占用态": "已清",
                "核对": "回执三要素齐（克隆号/作废时/回执号）且占用同事务已清",
            }

    # ------------------------------------------------------------ 拉起核对 / 核证

    def 拉起核对(self) -> dict:
        """载入夹具/服务拉起时执行：半写拦截 + 泄漏登记 + 失败闭合修复。"""
        c = self.c
        检查点: list[dict] = []
        with 即时事务(c):
            坏回执 = c.execute(
                """SELECT * FROM 作废回执表
                   WHERE 写入态!='完整'
                      OR 回执号 NOT LIKE ?
                      OR 克隆号='' OR 克隆号 IS NULL
                      OR 作废时='' OR 作废时 IS NULL""",
                (回执前缀 + "-%",),
            ).fetchall()
            for r in 坏回执:
                码 = 错码_半写 if r["写入态"] == "半写" else 错码_回执空
                cp = {
                    "核对点": "回执半写拉起", "克隆号": r["克隆号"] or "(空)",
                    "废回号": r["回执号"] or "(空)", "结果": "拦截", "错码": 码,
                }
                克 = r["克隆号"] or ""
                if 克:
                    o = c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (克,)).fetchone()
                    if o is not None and o["占用态"] != "已清":
                        # 半写回执行本身证明作废意图已落盘一半：占用列必须清干净。
                        c.execute("UPDATE 克隆占用 SET 占用态='已清' WHERE 克隆号=?", (克,))
                        cp["处置"] = "半写拉起：占用列已清"
                    elif o is not None:
                        cp["处置"] = "占用列本已清"
                    else:
                        cp["处置"] = "无占用行（仅拦截回执）"
                检查点.append(cp)

            泄漏 = c.execute(
                """SELECT o.克隆号 AS 克隆号, o.续凭号 AS 续凭号
                   FROM 克隆占用 o
                   LEFT JOIN 作废回执表 r
                     ON r.克隆号 = o.克隆号 AND r.写入态='完整'
                    AND r.回执号 LIKE ? AND r.作废时!=''
                   WHERE o.占用态='已清' AND r.克隆号 IS NULL""",
                (回执前缀 + "-%",),
            ).fetchall()
            for o in 泄漏:
                检查点.append({
                    "核对点": "作废回执空", "克隆号": o["克隆号"], "废回号": "",
                    "结果": "续启必红", "错码": 错码_回执空, "处置": "保持占用已清，闸口拒绝旧续启",
                })
        完整数 = c.execute("SELECT COUNT(*) FROM 作废回执表 WHERE 写入态='完整'").fetchone()[0]
        半写数 = c.execute("SELECT COUNT(*) FROM 作废回执表 WHERE 写入态!='完整'").fetchone()[0]
        return {"检查点": 检查点, "完整回执数": 完整数, "半写回执数": 半写数}

    def 同屏册(self) -> list[dict]:
        """废回号与克隆号同一行返回（同屏/按克隆号回翻的数据源）。"""
        rows = self.c.execute("SELECT * FROM 克隆作废同屏 ORDER BY 启时 DESC, 克隆号").fetchall()
        return [dict(r) for r in rows]

    def 核回执归属(self, 克隆号: str, 回执号: str) -> dict:
        """按克隆号核验回执归属；邻克隆回执串用即抛错码「邻克隆回执禁串」。"""
        r = self.c.execute("SELECT * FROM 作废回执表 WHERE 回执号=?", (回执号,)).fetchone()
        if r is None:
            raise 作废异常(错码_回执空, f"回执不存在：{回执号}")
        if not self.回执完整(r):
            raise 作废异常(错码_半写, f"回执 {回执号} 非完整有效回执")
        if r["克隆号"] != 克隆号:
            raise 作废异常(
                错码_邻串,
                f"回执 {回执号} 属于克隆 {r['克隆号']}，禁止用于 {克隆号}",
            )
        return dict(r)

    def 作废核(self) -> dict:
        """同批核证：克隆号 / 作废回执有无 / 占用态 / 核对点；
        并把克隆册、快照簿引用列、影卷核主链核对放在同一批报告里。"""
        c = self.c
        点: list[dict] = []
        完整 = c.execute("SELECT * FROM 作废回执表 WHERE 写入态='完整' ORDER BY 作废时").fetchall()
        for r in 完整:
            齐 = self.回执完整(r)
            点.append({
                "核对点": "回执三要素", "克隆号": r["克隆号"], "废回号": r["回执号"],
                "作废时": r["作废时"], "结果": "通过" if 齐 else "缺项",
            })
            k = c.execute("SELECT 克隆号 FROM 克隆册 WHERE 克隆号=?", (r["克隆号"],)).fetchone()
            o = c.execute("SELECT 占用态 FROM 克隆占用 WHERE 克隆号=?", (r["克隆号"],)).fetchone()
            点.append({
                "核对点": "克隆册同批", "克隆号": r["克隆号"], "废回号": r["回执号"],
                "结果": "通过" if k else "克隆册缺失",
            })
            点.append({
                "核对点": "占用已清", "克隆号": r["克隆号"], "废回号": r["回执号"],
                "占用态": o["占用态"] if o else "无占用行",
                "结果": "通过" if o and o["占用态"] == "已清" else "异常",
            })

        引用组 = c.execute(
            "SELECT 来源快照 AS 快, COUNT(*) AS n FROM 克隆册 WHERE 来源快照!='' GROUP BY 来源快照"
        ).fetchall()
        for g in 引用组:
            s = c.execute("SELECT 引用数, 态 FROM 快照簿 WHERE 快照号=?", (g["快"],)).fetchone()
            引用数 = s["引用数"] if s else None
            ok = s is not None and 引用数 >= g["n"]
            点.append({
                "核对点": "快照簿引用列", "快照号": g["快"], "本批克隆数": g["n"],
                "引用数": 引用数, "结果": "通过" if ok else "引用不符",
            })

        主核 = 影卷栈.影卷核(c)
        点.append({
            "核对点": "影卷核同批", "结果": 主核["核对位"],
            "引用和": 主核["引用和"], "克隆数": 主核["克隆数"], "活快照": 主核["有效快照"],
        })

        硬项 = [p for p in 点 if p["核对点"] in ("回执三要素", "克隆册同批", "占用已清", "快照簿引用列")]
        硬过 = all(p["结果"] == "通过" for p in 硬项)
        return {
            "核对位": "通过" if 硬过 and 主核["核对位"] == "通过" else "未齐",
            "核对点": 点,
            "影卷核": 主核,
            "同屏": self.同屏册(),
            "拉起核对": self.拉起核对(),
        }


# ---------------------------------------------------------------- 夹具装载

def 从夹具建台(c: sqlite3.Connection, fx: dict, 单调: Optional[Callable[[], float]] = None) -> 作废台:
    """按夹具头构建台并播种克隆/回执。头.超时毫秒 是唯一阈值来源（默认 80）。"""
    头 = fx.get("头") or {}
    超时 = int(头.get("超时毫秒", 默认超时毫秒))
    台 = 作废台(c, 超时毫秒=超时, 单调=单调)
    ts = 台.时刻钟()
    base_now = 台.单调()
    for k in fx.get("克隆", []):
        克号 = k["克隆号"]
        卷号 = k.get("卷号") or f"克卷-{克号[-6:]}"
        续凭 = k.get("续凭号") or f"{续凭前缀}-FIX-{克号}"
        占用态 = k.get("占用态", "占用中")
        偏移 = int(k.get("截止偏移毫秒", 超时))
        c.execute(
            "INSERT OR IGNORE INTO 克隆册(克隆号,卷号,来源快照,启时) VALUES(?,?,?,?)",
            (克号, 卷号, k.get("来源快照", ""), ts),
        )
        c.execute(
            """INSERT OR REPLACE INTO 克隆占用
               (克隆号,来源入口,占用态,续凭号,起时,截止单调,超时毫秒,来源快照,卷号)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (克号, k.get("来源入口", "夹具载入"), 占用态, 续凭, ts,
             base_now + 偏移 / 1000.0, int(k.get("超时毫秒", 超时)),
             k.get("来源快照", ""), 卷号),
        )
    for r in fx.get("回执", []):
        c.execute(
            """INSERT OR REPLACE INTO 作废回执表
               (回执号,克隆号,作废时,作废单调,写入态,来源夹具,备注)
               VALUES(?,?,?,?,?,?,?)""",
            (r["回执号"], r.get("克隆号", ""), r.get("作废时", ""),
             float(r.get("作废单调", 0)), r.get("写入态", "完整"),
             fx.get("夹具名", ""), r.get("备注", "")),
        )
    c.commit()
    return 台


def 备样主链(c: sqlite3.Connection, 卷号: str = "卷甲") -> dict:
    """造一条完整主链样例：清台 -> 源卷 -> 活快照（供新克隆入口与同批核证）。"""
    影卷栈.演示清台(c)
    return 影卷栈.演示快照(c, 卷号)
