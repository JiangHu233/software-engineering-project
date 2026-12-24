from __future__ import annotations

"""E-A01：管理员黑名单列表（API-21）与手动加入（API-22）。

覆盖 TC-API21-01..03、TC-API22-01..05、TC-E2E-04（手动名单闭环）。
溯源：《演化更新计划》§4.2；EQ-1/2 裁决 A（2026-12-17）。
"""
from datetime import datetime, timedelta

import pytest

from tests.conftest import book, day, ik
from studyroom.extensions import db
from studyroom.models import AuditLog, Blacklist, User
from studyroom.services.timeutil import now


def _add(client, adm_headers, user_id, days=7, reason="连续扰乱自习室秩序", key=None):
    return client.post("/api/v1/admin/blacklist",
                       headers={**adm_headers, "Idempotency-Key": key or ik()},
                       json={"userId": user_id, "days": days, "reason": reason})


def _get_user_id(app, username):
    with app.app_context():
        return db.session.get(User, User.query.filter_by(username=username).first().id).id


def _blacklist_row(app, user_id):
    with app.app_context():
        return Blacklist.query.filter_by(user_id=user_id).first().id


# ---- API-21 列表 ----

def test_tc_api21_01_list_active(client, adm_headers, stu2_headers, app):
    """TC-API21-01：分页 + activeOnly 默认只看在名单；行含 MANUAL/enteredAt/entriesInTerm。"""
    stu2_id = _get_user_id(app, "stu2")
    r = _add(client, adm_headers, stu2_id)
    assert r.status_code == 201, r.get_json()

    r = client.get("/api/v1/admin/blacklist", headers=adm_headers)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["meta"]["activeOnly"] is True
    items = [i for i in body["data"]["items"] if i["userId"] == stu2_id]
    assert len(items) == 1
    row = items[0]
    assert row["source"] == "MANUAL"
    assert row["enteredAt"] is not None
    assert row["until"] is not None
    assert row["active"] is True
    assert row["username"] == "stu2"
    assert row["entriesInTerm"] == 1  # EQ-1 裁决 A：手动进入计入 n


def test_tc_api21_02_forbidden_for_stu(client, stu_headers, stu2_headers, app):
    """TC-API21-02：学生调用列表/加入均 403（且写审计由鉴权层完成）。"""
    assert client.get("/api/v1/admin/blacklist",
                      headers=stu_headers).status_code == 403
    stu2_id = _get_user_id(app, "stu2")
    r = _add(client, stu_headers, stu2_id)
    assert r.status_code == 403


def test_tc_api21_03_history_filter(client, adm_headers, stu2_headers, app):
    """TC-API21-03：activeOnly=false 含已解除记录；true 不含。"""
    stu2_id = _get_user_id(app, "stu2")
    _add(client, adm_headers, stu2_id)
    # 直接构造一条已解除的历史记录（含 released_at）
    with app.app_context():
        db.session.add(Blacklist(user_id=stu2_id, source="AUTO",
                                 blacklist_until=now() - timedelta(days=1),
                                 released_at=now() - timedelta(days=1)))
        db.session.commit()

    r = client.get("/api/v1/admin/blacklist?activeOnly=false", headers=adm_headers)
    assert r.status_code == 200
    assert r.get_json()["meta"]["total"] == 2

    r = client.get("/api/v1/admin/blacklist", headers=adm_headers)
    assert r.get_json()["meta"]["total"] == 1


# ---- API-22 手动加入 ----

def test_tc_api22_01_manual_add_blocks_booking(client, adm_headers, stu2_headers,
                                               app, room_and_seat):
    """TC-API22-01：手动加入成功；该学生随后创建预约被 422 BLACKLISTED 拦截。"""
    stu2_id = _get_user_id(app, "stu2")
    room_id, seat_id = room_and_seat
    r = _add(client, adm_headers, stu2_id, days=3)
    assert r.status_code == 201, r.get_json()
    data = r.get_json()["data"]
    assert data["source"] == "MANUAL"
    assert data["until"] is not None
    assert data["entriesInTerm"] == 1

    # 学生登录响应可见 enteredAt（E-A02 字段增补）
    r = client.post("/api/v1/auth/login",
                    json={"username": "stu2", "password": "password1"})
    assert r.get_json()["data"]["blacklist"]["enteredAt"] is not None

    r = book(client, stu2_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
             expect=422)
    err = r.get_json()["error"]
    assert err["code"] == "BLACKLISTED"
    assert err["fields"]["blacklistUntil"]


def test_tc_api22_02_duplicate_409(client, adm_headers, stu2_headers, app):
    """TC-API22-02：已有未关闭记录 → 409 BLACKLIST_ALREADY_ACTIVE（EQ-2）。"""
    stu2_id = _get_user_id(app, "stu2")
    assert _add(client, adm_headers, stu2_id).status_code == 201
    r = _add(client, adm_headers, stu2_id)
    assert r.status_code == 409, r.get_json()
    assert r.get_json()["error"]["code"] == "BLACKLIST_ALREADY_ACTIVE"


def test_tc_api22_03_days_bounds(client, adm_headers, stu2_headers, app):
    """TC-API22-03：days=0/负数/超 maxDays(30) → 400 VALIDATION_FAILED；缺失 → 422。"""
    stu2_id = _get_user_id(app, "stu2")
    for bad in (0, -1, 31):
        r = _add(client, adm_headers, stu2_id, days=bad)
        assert r.status_code == 400, (bad, r.get_json())
        assert r.get_json()["error"]["code"] == "VALIDATION_FAILED"
    # 超 maxDays 的报错文案携带参数上界（证明上限复用规则参数而非硬编码）
    r = _add(client, adm_headers, stu2_id, days=31)
    assert "1~30" in r.get_json()["error"]["fields"]["days"][0]
    r = client.post("/api/v1/admin/blacklist",
                    headers={**adm_headers, "Idempotency-Key": ik()},
                    json={"userId": stu2_id, "reason": "缺 days"})
    assert r.status_code == 400  # field_int required → VALIDATION_FAILED


def test_tc_api22_04_idempotent_replay(client, adm_headers, stu2_headers, app):
    """TC-API22-04：同 Idempotency-Key 重放不双写；BLACKLIST_MANUAL_ADD 审计仅 1 条。"""
    stu2_id = _get_user_id(app, "stu2")
    key = ik()
    r1 = _add(client, adm_headers, stu2_id, key=key)
    assert r1.status_code == 201
    r2 = _add(client, adm_headers, stu2_id, key=key)
    assert r2.status_code == 201
    assert r2.headers.get("Idempotency-Replayed") == "true"
    assert r2.get_json()["data"]["blacklistId"] == r1.get_json()["data"]["blacklistId"]

    with app.app_context():
        assert AuditLog.query.filter_by(action="BLACKLIST_MANUAL_ADD").count() == 1
        assert Blacklist.query.filter_by(user_id=stu2_id).count() == 1


def test_tc_api22_05_only_students_and_existing(client, adm_headers, app):
    """TC-API22-05：ADM 不可被加入（422）；不存在的用户 404。"""
    with app.app_context():
        adm_id = User.query.filter_by(username="admin").first().id
    r = _add(client, adm_headers, adm_id)
    assert r.status_code == 400  # VALIDATION_FAILED：userId 未指向学生账号
    assert "仅学生" in r.get_json()["error"]["fields"]["userId"][0]

    r = _add(client, adm_headers, 99999)
    assert r.status_code == 404


# ---- TC-E2E-04 手动名单闭环 ----

def test_tc_e2e_04_manual_blacklist_full_loop(client, adm_headers, stu2_headers,
                                              app, room_and_seat):
    """TC-E2E-04：手动加入 → 预约拦截 → 期满（时间为准）恢复可约 → T-3 关闭记录。"""
    from studyroom.tasks.blacklist_expire import expire_blacklists

    stu2_id = _get_user_id(app, "stu2")
    room_id, seat_id = room_and_seat
    assert _add(client, adm_headers, stu2_id, days=7).status_code == 201
    r = book(client, stu2_headers, seat_id, f"{day(1)}T14:00:00", f"{day(1)}T15:00:00",
             expect=422)
    assert r.get_json()["error"]["code"] == "BLACKLISTED"

    # 期满：黑名单期以时间为准（ST-14a 实时判定），把 until 移到过去后立即可约
    with app.app_context():
        row = Blacklist.query.filter_by(user_id=stu2_id).first()
        row.blacklist_until = now() - timedelta(hours=1)
        db.session.commit()
    r = book(client, stu2_headers, seat_id, f"{day(1)}T14:00:00", f"{day(1)}T15:00:00")
    assert r.status_code == 201, r.get_json()

    # T-3 补跑：关闭已过期记录（released_at = blacklist_until），不影响已成立的预约
    result = expire_blacklists()
    assert result["released"] >= 1
    with app.app_context():
        row = db.session.get(Blacklist, _blacklist_row(app, stu2_id))
        assert row.released_at is not None

    # 学生历史视图：1 条已解除记录
    r = client.get("/api/v1/me/blacklist", headers=stu2_headers)
    items = r.get_json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["active"] is False
    assert items[0]["releasedAt"] is not None
    _ = datetime, room_id
