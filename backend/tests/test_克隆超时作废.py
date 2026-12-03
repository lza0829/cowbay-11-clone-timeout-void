# -*- coding: utf-8 -*-
"""克隆超时作废的 HTTP 贯通测试：/新克隆入口 与 /旧克隆续启 分键，
扫描/回执表/续启闸经 FastAPI 路由全链路打通。"""
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["数据目录"] = str(Path(__file__).resolve().parent / "_testdata")

from app.main import app  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("数据目录", str(tmp_path))
    from app import seed
    import app.db as dbmod

    dbmod.数据目录 = Path(tmp_path)
    dbmod.库路径 = Path(tmp_path) / "影卷.db"
    seed.初始化库()
    return TestClient(app)


def test_空桩登记为实装且作废册同屏(client):
    rows = client.get("/空桩").json()
    桩 = [r for r in rows if r["名"] == "克隆超时作废"]
    assert 桩 and 桩[0]["态"] == "实装"
    r = client.get("/克隆作废册")
    assert r.status_code == 200
    data = r.json()
    assert data["默认超时毫秒"] == 80
    assert "monotonic" in data["扫描时钟"]
    assert isinstance(data["行"], list)


def test_HTTP联调收口_先作废后续启红_再新克隆绿(client):
    assert client.post("/演示清台").status_code == 200
    快 = client.post("/演示快照", json={"卷号": "卷甲"}).json()["快照号"]

    新1 = client.post("/新克隆入口", json={"快照号": 快}).json()
    assert 新1["态"] == "绿"
    assert 新1["克隆号"].startswith("克-")
    assert 新1["续凭号"].startswith("续凭-")

    time.sleep(0.12)  # 越过夹具/默认 80ms
    扫 = client.post("/超时扫描").json()
    废 = [x for x in 扫["作废"] if x.get("克隆号") == 新1["克隆号"]]
    assert len(废) == 1 and 废[0]["废回号"].startswith("废回-")
    废回 = 废[0]["废回号"]

    红 = client.post("/旧克隆续启", json={"克隆号": 新1["克隆号"], "续凭号": 新1["续凭号"]})
    assert 红.status_code == 200
    rj = 红.json()
    assert rj["态"] == "红" and rj["错码"] == "克隆已作废" and rj["废回号"] == 废回

    # 错续凭同样红（号段/凭证分离）
    错键 = client.post("/旧克隆续启", json={"克隆号": 新1["克隆号"], "续凭号": "续凭-瞎填"}).json()
    assert 错键["态"] == "红"

    新2 = client.post("/新克隆入口", json={"快照号": 快}).json()
    assert 新2["态"] == "绿" and 新2["克隆号"] != 新1["克隆号"]

    核 = client.get("/作废核对").json()
    assert 核["核对位"] == "通过"
    assert 核["影卷核"]["核对位"] == "通过"

    册 = {r["克隆号"]: r for r in client.get("/克隆作废册").json()["行"]}
    assert 册[新1["克隆号"]]["废回号"] == 废回 and 册[新1["克隆号"]]["占用态"] == "已清"
    assert 册[新2["克隆号"]]["废回号"] == "" and 册[新2["克隆号"]]["占用态"] == "占用中"


def test_HTTP载入leak夹具_回执空续启红(client):
    r = client.post("/载入作废夹具", json={"夹具": "clone_void_leak"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["头超时毫秒"] == 80
    assert any(p["核对点"] == "作废回执空" for p in body["拉起核对"]["检查点"])
    续 = client.post("/旧克隆续启", json={"克隆号": "克-LEAK-01", "续凭号": "续凭-LEAK-01-KEY"})
    assert 续.status_code == 200
    j = 续.json()
    assert j["态"] == "红" and j["错码"] == "作废回执空"


def test_HTTP半写拉起_占用清且续启不假绿(client):
    client.post("/载入作废夹具", json={"夹具": "clone_void_halfwrite"})
    h2 = client.get("/克隆作废册").json()["行"]
    row = [r for r in h2 if r["克隆号"] == "克-HALF-02"][0]
    assert row["占用态"] == "已清"
    r = client.post("/旧克隆续启", json={"克隆号": "克-HALF-02", "续凭号": "续凭-HALF-02-KEY"}).json()
    assert r["态"] == "红" and r["错码"] == "作废回执半写"


def test_HTTP邻克隆回执串用_400(client):
    client.post("/载入作废夹具", json={"夹具": "clone_void_neighbor_cross"})
    r = client.get("/回执归属", params={"克隆号": "克-NEIB", "回执号": "废回-NEIA-0001"})
    assert r.status_code == 400
    assert r.json()["detail"]["错码"] == "邻克隆回执禁串"
    # 正确归属可核
    ok = client.get("/回执归属", params={"克隆号": "克-NEIA", "回执号": "废回-NEIA-0001"})
    assert ok.status_code == 200 and ok.json()["克隆号"] == "克-NEIA"
