from __future__ import annotations

"""E-C01：现场扫码签到通道（API-25 + API-08 增补 checkinCode）。

覆盖 TC-API25-01..02、TC-API08-04..07、TC-E2E-05。
开关经 API-19 规则参数真实切换（EQ-4：requireCheckinCode GLOBAL 默认 OFF）。
"""
from datetime import datetime, timedelta

from tests.conftest import book, day, ik, shift_reservation
from studyroom.models import AuditLog, CheckinCode


def _enable_checkin_code(client, adm_headers):
    """经 API-19 把 requireCheckinCode 置 ON（版本化 + reason 四项启发式全走真实路径）。"""
    r = client.get("/api/v1/admin/rule-parameters", headers=adm_headers)
    version = r.get_json()["data"]["version"]
    r = client.put("/api/v1/admin/rule-parameters",
                   headers={**adm_headers, "Idempotency-Key": ik()},
                   json={"version": version,
                         "params": {"requireCheckinCode": True},
                         "reason": "灰度启用扫码签到，生效日期 2026-12-17，批准人：组长，依据：EQ-4 裁决"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["data"]


def _issue_code(client, adm_headers, room_id):
    return client.post(f"/api/v1/admin/rooms/{room_id}/checkin-code",
                       headers={**adm_headers, "Idempotency-Key": ik()}, json={})


def _shift_into_window(app, rid, minutes_offset=0):
    base = datetime.now().replace(microsecond=0)
    shift_reservation(app, rid,
                      starts_at=base + timedelta(minutes=minutes_offset),
                      ends_at=base + timedelta(minutes=minutes_offset + 120),
                      sync_occupancy=True)


# ---- API-25 签到码 ----

def test_tc_api25_01_issue_code(client, adm_headers, room_and_seat):
    """TC-API25-01：发码成功（8 位大写、当日、轮换=false、审计 1 条）。"""
    room_id, _ = room_and_seat
    r = _issue_code(client, adm_headers, room_id)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["data"]
    assert len(data["code"]) == 8 and data["code"].isupper()
    assert data["rotated"] is False
    assert data["expiresAt"].endswith("T00:00:00")  # 当日 24:00 = 次日 T00:00（R-2）

    with client.application.app_context():
        assert AuditLog.query.filter_by(action="CHECKIN_CODE_ISSUED").count() == 1


def test_tc_api25_02_rotate_code(client, adm_headers, room_and_seat):
    """TC-API25-02：同日再次发码 = 轮换，旧码立即失效。"""
    room_id, _ = room_and_seat
    old = _issue_code(client, adm_headers, room_id).get_json()["data"]["code"]
    r = _issue_code(client, adm_headers, room_id)
    assert r.status_code == 200
    data = r.get_json()["data"]
    assert data["rotated"] is True
    assert data["code"] != old

    with client.application.app_context():
        assert CheckinCode.query.filter_by(room_id=room_id).count() == 1  # U-9：仍一条


# ---- API-08 增补：开关两侧行为 ----

def test_tc_api08_04_off_regression(client, adm_headers, stu_headers, app, room_and_seat):
    """TC-API08-04：开关 OFF（默认）——即使房间已有当日码，不带码照常签到。"""
    room_id, seat_id = room_and_seat
    _issue_code(client, adm_headers, room_id)  # 房间有码，但开关 OFF
    rid = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
               ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid)
    r = client.post(f"/api/v1/reservations/{rid}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["status"] == "CHECKED_IN"


def test_tc_api08_05_on_missing_code(client, adm_headers, stu_headers, app, room_and_seat):
    """TC-API08-05：ON + 缺码 → 422 CHECKIN_CODE_REQUIRED，状态保持 BOOKED。"""
    room_id, seat_id = room_and_seat
    _issue_code(client, adm_headers, room_id)
    _enable_checkin_code(client, adm_headers)
    rid = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
               ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid)
    r = client.post(f"/api/v1/reservations/{rid}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 422, r.get_json()
    assert r.get_json()["error"]["code"] == "CHECKIN_CODE_REQUIRED"

    r = client.get(f"/api/v1/reservations/{rid}", headers=stu_headers)
    assert r.get_json()["data"]["status"] == "BOOKED"


def test_tc_api08_06_on_wrong_code(client, adm_headers, stu_headers, app, room_and_seat):
    """TC-API08-06：ON + 错码 → 422 CHECKIN_CODE_INVALID；小写输入可匹配（核验统一大写）。"""
    room_id, seat_id = room_and_seat
    code = _issue_code(client, adm_headers, room_id).get_json()["data"]["code"]
    _enable_checkin_code(client, adm_headers)
    rid = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
               ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid)
    r = client.post(f"/api/v1/reservations/{rid}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()},
                    json={"checkinCode": "XXXXXXXX"})
    assert r.status_code == 422
    assert r.get_json()["error"]["code"] == "CHECKIN_CODE_INVALID"
    _ = code


def test_tc_api08_07_on_correct_code_and_replay(client, adm_headers, stu_headers,
                                                app, room_and_seat):
    """TC-API08-07：ON + 正确码签到成功；已签到后重放不再索码（幂等）。"""
    room_id, seat_id = room_and_seat
    code = _issue_code(client, adm_headers, room_id).get_json()["data"]["code"]
    _enable_checkin_code(client, adm_headers)
    rid = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00",
               ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid)
    r = client.post(f"/api/v1/reservations/{rid}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()},
                    json={"checkinCode": code.lower()})  # 大小写不敏感
    assert r.status_code == 200, r.get_json()
    first_in = r.get_json()["data"]["checkedInAt"]

    # 已 CHECKED_IN 后再调（新幂等键、不带码）：幂等返回，不覆盖 checkedInAt
    r = client.post(f"/api/v1/reservations/{rid}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 200
    assert r.get_json()["data"]["checkedInAt"] == first_in


# ---- TC-E2E-05 扫码全链 + T-1 兜底不受影响 ----

def test_tc_e2e_05_scan_checkin_full_chain(client, adm_headers, stu_headers,
                                           stu2_headers, app, room_and_seat):
    """TC-E2E-05：发码 → 凭码签到 → 签退全链；同房间未签到他人仍被 T-1 判违约。"""
    from studyroom.tasks.scan_timeouts import scan_no_show

    room_id, seat_id = room_and_seat
    code = _issue_code(client, adm_headers, room_id).get_json()["data"]["code"]
    _enable_checkin_code(client, adm_headers)

    # stu1：凭码签到 → 签退
    rid1 = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T12:00:00",
                ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid1)
    r = client.post(f"/api/v1/reservations/{rid1}/check-in",
                    headers={**stu_headers, "Idempotency-Key": ik()},
                    json={"checkinCode": code})
    assert r.status_code == 200, r.get_json()
    r = client.post(f"/api/v1/reservations/{rid1}/check-out",
                    headers={**stu_headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 200, r.get_json()

    # stu2：预约后超过签到窗口未签到 → T-1 照常判 NO_SHOW（与签到码通道无关）
    rid2 = book(client, stu2_headers, seat_id, f"{day(2)}T10:00:00", f"{day(2)}T12:00:00",
                ).get_json()["data"]["reservationId"]
    _shift_into_window(app, rid2, minutes_offset=-30)  # 窗口 15 分钟，已越界
    result = scan_no_show()
    assert result["succeeded"] >= 1, result

    r = client.get("/api/v1/me/violations?page=1&pageSize=10", headers=stu2_headers)
    items = r.get_json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["kind"] == "NO_SHOW"
