from __future__ import annotations

"""E-D01：按时段上座率统计（API-26，口径 C-8）。

覆盖 TC-API26-01..04。用昨天作统计日，直接落库构造已知预约/签到集合，
断言每小时比率的精确值（手工 SQL 抽样核对法的自动化版，AV-08 抽样思想）。
"""
from datetime import datetime, timedelta

from tests.conftest import day
from studyroom.extensions import db
from studyroom.models import Reservation, Room, Seat, User
from studyroom.services.timeutil import now


def _yesterday() -> str:
    return day(-1)


def _mk_reservation(app, seat_id, user_id, *, starts, ends, status, ci=None, co=None):
    with app.app_context():
        r = Reservation(user_id=user_id, seat_id=seat_id, starts_at=starts, ends_at=ends,
                        status=status, checked_in_at=ci, checked_out_at=co)
        db.session.add(r)
        db.session.commit()
        return r.id


def _setup_two_seats_and_data(app, client, room_and_seat, stu_headers, stu2_headers):
    """昨天：seat1 用满 10-12 点；seat2 用 11-12 点。→ h10=0.5, h11=1.0，其余 0。"""
    with app.app_context():
        stu1_id = User.query.filter_by(username="stu1").first().id
        stu2_id = User.query.filter_by(username="stu2").first().id
        room_id, seat1 = room_and_seat
        seat2 = Seat(room_id=room_id, label="T02", zone="A区", state="AVAILABLE")
        seat2.features = ["电源"]
        db.session.add(seat2)
        db.session.commit()
        seat2_id = seat2.id

    d = _yesterday()
    _mk_reservation(app, seat1, stu1_id,
                    starts=datetime.fromisoformat(f"{d}T10:00:00"),
                    ends=datetime.fromisoformat(f"{d}T12:00:00"),
                    status="COMPLETED",
                    ci=datetime.fromisoformat(f"{d}T10:00:00"),
                    co=datetime.fromisoformat(f"{d}T12:00:00"))
    _mk_reservation(app, seat2_id, stu2_id,
                    starts=datetime.fromisoformat(f"{d}T11:00:00"),
                    ends=datetime.fromisoformat(f"{d}T12:00:00"),
                    status="COMPLETED",
                    ci=datetime.fromisoformat(f"{d}T11:00:00"),
                    co=datetime.fromisoformat(f"{d}T12:00:00"))
    return seat1, seat2_id


def _hours_of(data, room_id):
    room = [r for r in data["rooms"] if r["roomId"] == room_id][0]
    return room, {h["hour"]: h for h in room["hours"]}


def test_tc_api26_01_exact_rates(client, adm_headers, stu_headers, stu2_headers,
                                 app, room_and_seat):
    """TC-API26-01：口径精确值——跨小时签到计入两格；分母=可用座位×60 分钟。"""
    room_id, seat1 = room_and_seat
    seat2_id = _setup_two_seats_and_data(app, client, room_and_seat,
                                         stu_headers, stu2_headers)
    _ = seat2_id
    r = client.get(f"/api/v1/admin/stats/occupancy?date={_yesterday()}&roomId={room_id}",
                   headers=adm_headers)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["data"]
    room, hours = _hours_of(data, room_id)
    assert room["availableSeats"] == 2
    assert hours[10]["occupancyRate"] == 0.5   # seat1 用满 1h ÷ (2×60min)
    assert hours[11]["occupancyRate"] == 1.0   # 两座满用 120min
    assert hours[12]["occupancyRate"] == 0.0   # 12 点整结束，本格不计
    assert hours[15]["occupancyRate"] == 0.0
    assert room["summary"]["dayOccupancyRate"] == 0.1071  # 180 / (2×60×14)
    _ = seat1


def test_tc_api26_02_early_leave_cancelled_noshow(client, adm_headers, stu_headers,
                                                  stu2_headers, app, room_and_seat):
    """TC-API26-02：早退按实际使用时长；CANCELLED 不计 reserved；NO_SHOW 不计分子但计 reserved。"""
    room_id, seat_id = room_and_seat
    _setup_two_seats_and_data(app, client, room_and_seat, stu_headers, stu2_headers)
    with app.app_context():
        stu1_id = User.query.filter_by(username="stu1").first().id
    d = _yesterday()
    # 早退：14:00 开始，14:30 实际签退（ends 16:00）→ h14 = 30/120 = 0.25
    _mk_reservation(app, seat_id, stu1_id,
                    starts=datetime.fromisoformat(f"{d}T14:00:00"),
                    ends=datetime.fromisoformat(f"{d}T16:00:00"),
                    status="COMPLETED",
                    ci=datetime.fromisoformat(f"{d}T14:00:00"),
                    co=datetime.fromisoformat(f"{d}T14:30:00"))
    # CANCELLED：seat 14:00-15:00 → 不进分子也不进 reserved
    _mk_reservation(app, seat_id, stu1_id,
                    starts=datetime.fromisoformat(f"{d}T14:00:00"),
                    ends=datetime.fromisoformat(f"{d}T15:00:00"),
                    status="CANCELLED")
    # NO_SHOW：VIOLATED 无签到 → 不进分子；reserved 计 1
    _mk_reservation(app, seat_id, stu1_id,
                    starts=datetime.fromisoformat(f"{d}T16:00:00"),
                    ends=datetime.fromisoformat(f"{d}T17:00:00"),
                    status="VIOLATED")

    r = client.get(f"/api/v1/admin/stats/occupancy?date={d}&roomId={room_id}",
                   headers=adm_headers)
    _, hours = _hours_of(r.get_json()["data"], room_id)
    assert hours[14]["occupancyRate"] == 0.25
    assert hours[14]["reservedSeats"] == 1          # 只有早退那条；CANCELLED 不计
    assert hours[15]["occupancyRate"] == 0.0        # 14:30 已退，15-16 点未使用
    assert hours[16]["occupancyRate"] == 0.0        # NO_SHOW 未使用
    assert hours[16]["reservedSeats"] == 1          # 但"约了没来"计入 reserved


def test_tc_api26_03_empty_and_no_seat_room(client, adm_headers, app):
    """TC-API26-03：空日期全 0 不报错；无座位房间比率返回 null（除零防护）。"""
    empty_room = None
    with app.app_context():
        empty_room = Room(name="无座自习室", location="5F", open_hour=8, close_hour=22)
        db.session.add(empty_room)
        db.session.commit()
        rid = empty_room.id
    r = client.get(f"/api/v1/admin/stats/occupancy?roomId={rid}&date={_yesterday()}",
                   headers=adm_headers)
    assert r.status_code == 200
    room = r.get_json()["data"]["rooms"][0]
    assert room["availableSeats"] == 0
    assert room["hours"][0]["occupancyRate"] is None
    assert room["summary"]["dayOccupancyRate"] is None

    # 全空日期（明天）
    r = client.get(f"/api/v1/admin/stats/occupancy?date={day(1)}", headers=adm_headers)
    assert r.status_code == 200
    assert r.get_json()["data"]["rooms"]  # 房间仍在，数值为 0


def test_tc_api26_04_forbidden_and_default_date(client, stu_headers, adm_headers):
    """TC-API26-04：STU → 403；缺 date 默认当天 → 200。"""
    r = client.get("/api/v1/admin/stats/occupancy", headers=stu_headers)
    assert r.status_code == 403
    r = client.get("/api/v1/admin/stats/occupancy", headers=adm_headers)
    assert r.status_code == 200
    assert r.get_json()["data"]["date"] == day(0)
    _ = now()


def test_tc_api26_05_bad_date_and_unknown_room(client, adm_headers):
    """补充：date 非法 → 400；roomId 不存在 → 404。"""
    r = client.get("/api/v1/admin/stats/occupancy?date=not-a-date", headers=adm_headers)
    assert r.status_code == 400
    r = client.get("/api/v1/admin/stats/occupancy?date=2026-01-01&roomId=99999",
                   headers=adm_headers)
    assert r.status_code == 404
