from __future__ import annotations

"""E-A02：学生端黑名单信息细化（enteredAt / API-23 历史）与演示账号（TASK-EA-02）。

覆盖 TC-API23-01..02、TC-CLI-01。
"""
from tests.conftest import _login
from studyroom.models import Blacklist, User
from studyroom.services.blacklist_service import manual_add
from studyroom.core.db_txn import immediate_transaction


def _stu_id(app, username):
    with app.app_context():
        return User.query.filter_by(username=username).first().id


def test_tc_api23_01_history_self_only(client, adm_headers, stu_headers, stu2_headers,
                                       app):
    """TC-API23-01：本人历史完整（enteredAt/until/source/active）；他人列表为空。"""
    stu1_id = _stu_id(app, "stu1")
    with app.app_context():
        with immediate_transaction():
            manual_add(stu1_id, days=5, reason="演示：手动加入")

    r = client.get("/api/v1/me/blacklist", headers=stu_headers)
    assert r.status_code == 200, r.get_json()
    items = r.get_json()["data"]["items"]
    assert len(items) == 1
    row = items[0]
    assert row["source"] == "MANUAL"
    assert row["enteredAt"] is not None
    assert row["until"] is not None
    assert row["active"] is True
    assert row["releasedAt"] is None

    r = client.get("/api/v1/me/blacklist", headers=stu2_headers)
    assert r.get_json()["data"]["items"] == []


def test_tc_api23_02_entered_at_consistent_across_payloads(client, stu_headers, app):
    """TC-API23-02：enteredAt 在 login/me/violations 三处一致出现。"""
    stu1_id = _stu_id(app, "stu1")
    with app.app_context():
        with immediate_transaction():
            row = manual_add(stu1_id, days=5, reason="演示：字段一致性")
        entered_iso = row.created_at.replace(microsecond=0).isoformat(sep="T")

    r = client.post("/api/v1/auth/login",
                    json={"username": "stu1", "password": "password1"})
    assert r.get_json()["data"]["blacklist"]["enteredAt"] == entered_iso

    r = client.get("/api/v1/auth/me", headers=stu_headers)
    assert r.get_json()["data"]["blacklist"]["enteredAt"] == entered_iso

    r = client.get("/api/v1/me/violations?page=1&pageSize=10", headers=stu_headers)
    summary = r.get_json()["data"]["summary"]
    assert summary["blacklistActive"] is True
    assert summary["blacklistEnteredAt"] == entered_iso


def test_tc_cli_01_seed_blacklist_demo(client, app):
    """TC-CLI-01：seed-blacklist-demo 幂等；演示账号走真实触发链
    （3 次 NO_SHOW → 3 分达阈值 → ST-13 自动进名单 7 天）。"""
    runner = app.test_cli_runner()
    result = runner.invoke(args=["seed-blacklist-demo"])
    assert result.exit_code == 0, result.output
    assert "黑名单演示账号就绪" in result.output
    # 进名单本身由下方 API 断言验证（score=3、blacklistActive、历史 1 条 AUTO）

    # 幂等：重复执行跳过
    result2 = runner.invoke(args=["seed-blacklist-demo"])
    assert result2.exit_code == 0
    assert "已存在，跳过" in result2.output

    # 登录 + 汇总断言
    headers = _login(client, "blacklisted", "blacklisted123")
    r = client.get("/api/v1/me/violations?page=1&pageSize=10", headers=headers)
    summary = r.get_json()["data"]["summary"]
    assert summary["violationScore"] == 3
    assert summary["blacklistActive"] is True
    assert summary["entriesInTerm"] == 1
    assert summary["blacklistEnteredAt"] is not None
    items = r.get_json()["data"]["items"]
    assert len(items) == 3
    assert all(i["kind"] == "NO_SHOW" for i in items)

    r = client.get("/api/v1/me/blacklist", headers=headers)
    history = r.get_json()["data"]["items"]
    assert len(history) == 1
    assert history[0]["source"] == "AUTO"

    _ = Blacklist


def test_tc_cli_02_seed_dev_data(client, app):
    """TC-CLI-02：seed-dev-data 幂等；三个固定账号可登录；统计/黑名单/预约有展示数据。"""
    from datetime import datetime, timedelta

    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed-demo"]).exit_code == 0
    result = runner.invoke(args=["seed-dev-data"])
    assert result.exit_code == 0, result.output
    assert "开发演示数据已生成" in result.output

    # 幂等：重复执行跳过
    result2 = runner.invoke(args=["seed-dev-data"])
    assert result2.exit_code == 0
    assert "已存在，跳过" in result2.output

    # 三个固定账号全部可登录
    for username, password in (("admin", "admin123"), ("student", "student123"),
                               ("blacklisted", "blacklisted123")):
        r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, (username, r.get_json())

    # 管理端：昨天上座率有数据；黑名单表有 ≥2 条（blacklisted + 背景 AUTO）
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
    adm = {"Authorization": "Bearer " + r.get_json()["data"]["token"]}
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    r = client.get(f"/api/v1/admin/stats/occupancy?date={yesterday}", headers=adm)
    assert r.status_code == 200
    rooms = r.get_json()["data"]["rooms"]
    assert rooms and rooms[0]["summary"]["dayOccupancyRate"] > 0

    r = client.get("/api/v1/admin/blacklist?activeOnly=true", headers=adm)
    assert r.get_json()["meta"]["total"] >= 2
    sources = {i["source"] for i in r.get_json()["data"]["items"]}
    assert "AUTO" in sources

    # 学生端：student 明天有 BOOKED 预约（"我的预约"与座位网格有内容）
    r = client.post("/api/v1/auth/login", json={"username": "student", "password": "student123"})
    stu = {"Authorization": "Bearer " + r.get_json()["data"]["token"]}
    r = client.get("/api/v1/me/reservations?page=1&pageSize=5", headers=stu)
    items = r.get_json()["data"]["items"]
    assert any(i["status"] == "BOOKED" for i in items)
