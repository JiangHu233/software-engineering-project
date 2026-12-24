"""回归：GET /me/violations 必须能带出预约摘要（曾在缺 Violation.reservation 关系时 500）。"""
from tests.conftest import book, day, ik


def test_my_violations_includes_reservation_summary(app, client, stu_headers, adm_headers,
                                                    room_and_seat):
    """登记一条违约后，学生违约列表 200 且含 reservationSummary。"""
    _, seat_id = room_and_seat
    r = book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00")
    rid = r.get_json()["data"]["reservationId"]
    with client.application.app_context():
        from studyroom.extensions import db as _db
        from studyroom.models import Reservation
        _db.session.get(Reservation, rid).status = "CHECKED_IN"
        _db.session.commit()
    reg = client.post(f"/api/v1/admin/reservations/{rid}/violations",
                      headers={**adm_headers, "Idempotency-Key": ik()},
                      json={"kind": "ON_SITE", "reason": "现场违规使用"})
    assert reg.status_code == 201, reg.get_json()

    r = client.get("/api/v1/me/violations?page=1&pageSize=10", headers=stu_headers)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()["data"]
    assert body["summary"]["violationScore"] == 1
    item = body["items"][0]
    assert item["kind"] == "ON_SITE"
    assert item["reservationSummary"]["roomName"] == "测试自习室"
    assert item["reservationSummary"]["seatLabel"] == "T01"
