"""GET /api/v1/rooms：前端页面支撑接口——角色可见性、字段、seatCount。"""
from tests.conftest import book, day


def _make_room(app, name, active=True):
    from studyroom.extensions import db
    from studyroom.models import Room
    with app.app_context():
        room = Room(name=name, location="测试楼", open_hour=8, close_hour=22, active=active)
        db.session.add(room)
        db.session.commit()
        return room.id


def test_rooms_requires_auth(client):
    r = client.get("/api/v1/rooms")
    assert r.status_code == 401
    assert r.get_json()["error"]["code"] == "UNAUTHENTICATED"


def test_rooms_field_shape_and_seat_count(client, stu_headers, adm_headers, room_and_seat):
    room_id, seat_id = room_and_seat
    book(client, stu_headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00")
    r = client.get("/api/v1/rooms", headers=stu_headers)
    assert r.status_code == 200
    item = r.get_json()["data"]["items"][0]
    assert set(item.keys()) == {"roomId", "name", "location", "openHour", "closeHour",
                                "active", "seatCount"}
    assert item["seatCount"] == 1
    # 学生端字段白名单延续 PS-01：不含占用者信息
    assert "userId" not in str(r.get_json())


def test_rooms_role_visibility(client, stu_headers, adm_headers, app, room_and_seat):
    """STU 仅见 active；ADM 见全部（含停用，便于恢复）。"""
    _make_room(app, "停用自习室", active=False)
    stu_r = client.get("/api/v1/rooms", headers=stu_headers)
    names = {i["name"] for i in stu_r.get_json()["data"]["items"]}
    assert "停用自习室" not in names

    adm_r = client.get("/api/v1/rooms", headers=adm_headers)
    by_name = {i["name"]: i for i in adm_r.get_json()["data"]["items"]}
    assert by_name["停用自习室"]["active"] is False
