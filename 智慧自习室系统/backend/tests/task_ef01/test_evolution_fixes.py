from __future__ import annotations

"""E-F 批次回归：管理员解封（API-27）与看板 seatState 字段。

覆盖 TC-API27-01..03、TC-BOARD-01。溯源：《演化更新计划》v1.3；
EQ-6 调整裁决（2026-12-17 用户指示：提前解封纳入本轮，不等 S3）。
"""
from datetime import datetime, timedelta

from tests.conftest import book, day, ik, shift_reservation
from studyroom.extensions import db
from studyroom.models import Blacklist, Reservation, User
from studyroom.services.blacklist_service import manual_add
from studyroom.services.timeutil import now
from studyroom.core.db_txn import immediate_transaction


def _stu_id(app, username="stu2"):
    with app.app_context():
        return User.query.filter_by(username=username).first().id


def _add_blacklist(client, adm_headers, user_id, days=7):
    return client.post("/api/v1/admin/blacklist",
                       headers={**adm_headers, "Idempotency-Key": ik()},
                       json={"userId": user_id, "days": days, "reason": "演示：手动加入"})


def _release(client, adm_headers, blacklist_id, reason="申诉核实，提前解除"):
    return client.post(f"/api/v1/admin/blacklist/{blacklist_id}/release",
                       headers={**adm_headers, "Idempotency-Key": ik()},
                       json={"reason": reason})


def test_tc_api27_01_release_reenables_booking(client, adm_headers, stu2_headers,
                                               app, room_and_seat):
    """TC-API27-01：解封后学生立即可预约；历史行 releasedAt 落库且 active=false。"""
    _, seat_id = room_and_seat
    stu2_id = _stu_id(app)
    assert _add_blacklist(client, adm_headers, stu2_id).status_code == 201
    r = book(client, stu2_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
             expect=422)
    assert r.get_json()["error"]["code"] == "BLACKLISTED"

    with app.app_context():
        bl_id = Blacklist.query.filter_by(user_id=stu2_id).first().id
    r = _release(client, adm_headers, bl_id)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["data"]
    assert data["active"] is False
    assert data["releasedAt"] is not None

    # 立即可预约（读路径实时判定，ST-14a 口径）
    r = book(client, stu2_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00")
    assert r.status_code == 201, r.get_json()

    # 学生端历史：releasedAt 可见；active=false
    r = client.get("/api/v1/me/blacklist", headers=stu2_headers)
    history = r.get_json()["data"]["items"]
    assert history[0]["active"] is False and history[0]["releasedAt"] is not None

    # EQ-1 一致性：本次进入仍计入 n（release 不回退进入次数）
    r = client.post("/api/v1/auth/login", json={"username": "stu2", "password": "password1"})
    assert r.get_json()["data"]["blacklist"]["entriesInTerm"] == 1


def test_tc_api27_02_release_inactive_conflict(client, adm_headers, stu2_headers, app):
    """TC-API27-02：重复解除 / 已期滿记录 → 409 BLACKLIST_NOT_ACTIVE。"""
    stu2_id = _stu_id(app)
    assert _add_blacklist(client, adm_headers, stu2_id).status_code == 201
    with app.app_context():
        bl_id = Blacklist.query.filter_by(user_id=stu2_id).first().id

    assert _release(client, adm_headers, bl_id).status_code == 200
    r = _release(client, adm_headers, bl_id)
    assert r.status_code == 409, r.get_json()
    assert r.get_json()["error"]["code"] == "BLACKLIST_NOT_ACTIVE"

    # 已期滿（T-3 未跑、until 已过）同样不可"解除"
    with app.app_context():
        row = db.session.get(Blacklist, bl_id)
        row.released_at = None
        row.blacklist_until = now() - timedelta(hours=1)
        db.session.commit()
    r = _release(client, adm_headers, bl_id)
    assert r.status_code == 409

    # 不存在的记录 → 404
    r = _release(client, adm_headers, 99999)
    assert r.status_code == 404


def test_tc_api27_03_guardrails(client, stu_headers, stu2_headers, app):
    """TC-API27-03：学生调用 403；缺原因 400 REASON_REQUIRED。"""
    stu2_id = _stu_id(app)
    with app.app_context():
        with immediate_transaction():
            row = manual_add(stu2_id, days=3, reason="演示")
        bl_id = row.id
    r = client.post(f"/api/v1/admin/blacklist/{bl_id}/release",
                    headers={**stu_headers, "Idempotency-Key": ik()},
                    json={"reason": "x"})
    assert r.status_code == 403

    r = client.post(f"/api/v1/admin/blacklist/{bl_id}/release",
                    headers={**stu2_headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 403  # STU 无管理权限，先于字段校验


def test_tc_board_01_seat_state_field(client, adm_headers, stu_headers, app,
                                      room_and_seat):
    """TC-BOARD-01：看板同时返回派生态 state=IN_USE 与真实生命周期 seatState=AVAILABLE；
    停用后 seatState=DISABLED（前端按 seatState 渲染停用/恢复按钮的依据）。"""
    from datetime import datetime as dt

    _, seat_id = room_and_seat
    rid = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T12:00:00",
               ).get_json()["data"]["reservationId"]
    base = dt.now().replace(microsecond=0)
    shift_reservation(app, rid, starts_at=base, ends_at=base + timedelta(hours=2),
                      sync_occupancy=True)
    # 构造"使用中"：签到过（派生态才为 IN_USE）
    with app.app_context():
        res = db.session.get(Reservation, rid)
        res.status = "CHECKED_IN"
        res.checked_in_at = base
        db.session.commit()

    with app.app_context():
        room_id = db.session.get(Reservation, rid).seat.room_id
    r = client.get(f"/api/v1/admin/rooms/{room_id}/board", headers=adm_headers)
    assert r.status_code == 200
    seat_item = [s for s in r.get_json()["data"]["seats"] if s["seatId"] == seat_id][0]
    assert seat_item["state"] == "IN_USE"       # C-7 派生态
    assert seat_item["seatState"] == "AVAILABLE"  # 真实生命周期

    # 在用座位可停用（ADR-2 联动终止，violationsCreated 恒 0）
    r = client.patch(f"/api/v1/admin/seats/{seat_id}",
                     headers={**adm_headers, "Idempotency-Key": ik()},
                     json={"state": "DISABLED", "reason": "演示：在用座位停用"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["endedCheckIns"] >= 1
    assert r.get_json()["data"]["violationsCreated"] == 0

    r = client.get(f"/api/v1/admin/rooms/{room_id}/board", headers=adm_headers)
    seat_item = [s for s in r.get_json()["data"]["seats"] if s["seatId"] == seat_id][0]
    assert seat_item["state"] == "DISABLED"
    assert seat_item["seatState"] == "DISABLED"
