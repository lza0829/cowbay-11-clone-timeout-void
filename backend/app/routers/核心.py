from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import 连接
from app.modules import 影卷栈
from app.modules import 克隆超时作废 as 作废模块

api = APIRouter()


def 行(r):
    return dict(r) if r is not None else None


@api.get("/健康")
def 健康():
    return {"ok": True, "服务": "影卷"}


@api.get("/总览")
def 总览():
    c = 连接()
    try:
        return 影卷栈.总览(c)
    finally:
        c.close()


@api.get("/空桩")
def 空桩列表():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 空桩 ORDER BY 名").fetchall()]
    c.close()
    return rows


@api.get("/卷册")
def 列卷():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 卷册 ORDER BY 入册时, 卷号").fetchall()]
    c.close()
    return rows


@api.get("/快照簿")
def 列快照():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 快照簿 ORDER BY 打时 DESC").fetchall()]
    c.close()
    return rows


@api.get("/cow层叠")
def 列层():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM cow层叠 ORDER BY 序").fetchall()]
    c.close()
    return rows


@api.get("/克隆册")
def 列克隆():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 克隆册 ORDER BY 启时 DESC").fetchall()]
    c.close()
    return rows


@api.get("/回滚点")
def 列回滚():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 回滚点 ORDER BY 落时 DESC").fetchall()]
    c.close()
    return rows


@api.get("/删账")
def 列删账():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 删账 ORDER BY 记时 DESC").fetchall()]
    c.close()
    return rows


@api.get("/影卷核")
def 核():
    c = 连接()
    try:
        return 影卷栈.影卷核(c)
    finally:
        c.close()


@api.post("/演示清台")
def 清台():
    c = 连接()
    try:
        return 影卷栈.演示清台(c)
    finally:
        c.close()


class 快照体(BaseModel):
    卷号: str = "卷甲"


@api.post("/演示快照")
def 打快照(body: 快照体):
    c = 连接()
    try:
        return 影卷栈.演示快照(c, body.卷号)
    except 影卷栈.影卷异常 as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


class 克隆体(BaseModel):
    快照号: str


@api.post("/自快照克隆")
def 克隆(body: 克隆体):
    c = 连接()
    try:
        return 影卷栈.自快照克隆(c, body.快照号)
    except 影卷栈.影卷异常 as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


class 删体(BaseModel):
    快照号: str


@api.post("/强删快照")
def 强删(body: 删体):
    c = 连接()
    try:
        return 影卷栈.强删快照(c, body.快照号)
    except 影卷栈.影卷异常 as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


class 回滚体(BaseModel):
    卷号: str
    目标快照: str


@api.post("/封印回滚点")
def 封印(body: 回滚体):
    c = 连接()
    try:
        return 影卷栈.封印回滚点(c, body.卷号, body.目标快照)
    except 影卷栈.影卷异常 as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


# ============================================================
# 克隆超时作废（扫描器侧权威回执架构）
# 两个入口分键：/新克隆入口（克-* + 续凭-*）与 /旧克隆续启（克隆号+续凭号）
# ============================================================

@api.get("/克隆作废册")
def 克隆作废册():
    """废回号与克隆号同屏的 joined 行：作废列（废回号/作废时/回执态）+ 占用列。"""
    c = 连接()
    try:
        台 = 作废模块.作废台(c)
        return {"行": 台.同屏册(), "扫描时钟": 作废模块.扫描时钟来源, "默认超时毫秒": 作废模块.默认超时毫秒}
    finally:
        c.close()


@api.get("/作废核对")
def 作废核对():
    c = 连接()
    try:
        return 作废模块.作废台(c).作废核()
    except 作废模块.作废异常 as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@api.post("/作废拉起核对")
def 作废拉起核对():
    """服务拉起/夹具载入后的半写拦截与泄漏登记。"""
    c = 连接()
    try:
        return 作废模块.作废台(c).拉起核对()
    finally:
        c.close()


class 新克隆入口体(BaseModel):
    快照号: str = ""
    超时毫秒: int = 80


@api.post("/新克隆入口")
def 新克隆入口(body: 新克隆入口体):
    """新克隆入口：独立键段，永远绿（除非无可用快照等硬错误）。"""
    c = 连接()
    try:
        台 = 作废模块.作废台(c, 超时毫秒=body.超时毫秒 or 80)
        return 台.新克隆入口(body.快照号 or None)
    except 作废模块.作废异常 as e:
        raise HTTPException(400, {"错码": e.错码, "详情": e.详情}) from e
    finally:
        c.close()


class 旧续启体(BaseModel):
    克隆号: str
    续凭号: str


@api.post("/旧克隆续启")
def 旧克隆续启(body: 旧续启体):
    """旧克隆续启入口：硬闸判定。业务红也返回 200 + ok:false/错码，供前端分色展示。"""
    c = 连接()
    try:
        return 作废模块.作废台(c).旧克隆续启(body.克隆号, body.续凭号)
    finally:
        c.close()


@api.post("/超时扫描")
def 超时扫描():
    """扫描器跑一轮：按 monotonic 截止到期的占用克隆原子作废并写废回回执。"""
    c = 连接()
    try:
        return 作废模块.作废台(c).扫一轮()
    finally:
        c.close()


class 夹具载入体(BaseModel):
    夹具: str = "clone_void_ok"


@api.post("/载入作废夹具")
def 载入作废夹具(body: 夹具载入体):
    """把 fixtures/clone_void_*.json 载入当前库并执行拉起核对（演示/联调用）。"""
    c = 连接()
    try:
        try:
            fx = 作废模块.载夹具(body.夹具)
        except FileNotFoundError as e:
            raise HTTPException(404, f"夹具不存在：{body.夹具}") from e
        台 = 作废模块.从夹具建台(c, fx)
        核 = 台.拉起核对()
        return {"夹具": body.夹具, "头超时毫秒": (fx.get("头") or {}).get("超时毫秒", 80),
                "拉起核对": 核, "同屏": 台.同屏册()}
    finally:
        c.close()


@api.get("/回执归属")
def 回执归属(克隆号: str, 回执号: str):
    """按克隆号核验废回归属；邻克隆串用返回 400 + 错码 邻克隆回执禁串。"""
    c = 连接()
    try:
        return dict(作废模块.作废台(c).核回执归属(克隆号, 回执号))
    except 作废模块.作废异常 as e:
        raise HTTPException(400, {"错码": e.错码, "详情": e.详情}) from e
    finally:
        c.close()
