from __future__ import annotations

"""E-B01：账号自助注册（API-24）。

覆盖 TC-API24-01..05。溯源：《演化更新计划》§4.2；EQ-3 裁决 A（开放注册 + IP 限流）。
"""
import pytest

from tests.conftest import book, day, ik
from studyroom.core import ratelimit


def _register(client, username="newstu", password="password1", **extra):
    body = {"username": username, "password": password, **extra}
    return client.post("/api/v1/auth/register", json=body)


def test_tc_api24_01_register_and_login(client):
    """TC-API24-01：注册成功 201，role=STU、accountStatus=ACTIVE；随后可直接登录。"""
    r = _register(client, display_name="新学生")
    assert r.status_code == 201, r.get_json()
    data = r.get_json()["data"]
    assert data["role"] == "STU"
    assert data["accountStatus"] == "ACTIVE"
    assert data["userId"] > 0

    r = client.post("/api/v1/auth/login",
                    json={"username": "newstu", "password": "password1"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["user"]["role"] == "STU"


def test_tc_api24_02_duplicate_username(client):
    """TC-API24-02：重名注册 → 409 USERNAME_TAKEN（U-5）。"""
    assert _register(client, username="dupstu").status_code == 201
    r = _register(client, username="dupstu")
    assert r.status_code == 409, r.get_json()
    assert r.get_json()["error"]["code"] == "USERNAME_TAKEN"


def test_tc_api24_03_validation_and_role_ignored(client):
    """TC-API24-03：弱口令/超长用户名 → 400；body 传 role 被忽略（防越权）。"""
    r = _register(client, username="weakpw", password="short1!")
    assert r.status_code == 400
    assert r.get_json()["error"]["code"] == "VALIDATION_FAILED"

    r = _register(client, username="x" * 41)
    assert r.status_code == 400

    r = _register(client, username="sneaky", password="password1", role="ADM")
    assert r.status_code == 201
    r = client.post("/api/v1/auth/login",
                    json={"username": "sneaky", "password": "password1"})
    assert r.get_json()["data"]["user"]["role"] == "STU"  # 列默认值，传入被忽略


def test_tc_api24_04_rate_limit_per_ip(app, client):
    """TC-API24-04：超过 RATE_LIMIT_REGISTER_PER_IP → 429（限流按 IP）。"""
    app.config["RATE_LIMIT_REGISTER_PER_IP"] = 2
    ratelimit._hits.clear()
    try:
        assert _register(client, username="rl1").status_code == 201
        assert _register(client, username="rl2").status_code == 201
        r = _register(client, username="rl3")
        assert r.status_code == 429, r.get_json()
        assert r.get_json()["error"]["code"] == "RATE_LIMITED"
    finally:
        app.config["RATE_LIMIT_REGISTER_PER_IP"] = 1000
        ratelimit._hits.clear()


def test_tc_api24_05_full_chain(client, room_and_seat):
    """TC-API24-05：注册 → 登录 → 建预约 → 取消，全链复用无异常。"""
    assert _register(client, username="chainstu").status_code == 201
    r = client.post("/api/v1/auth/login",
                    json={"username": "chainstu", "password": "password1"})
    headers = {"Authorization": f"Bearer {r.get_json()['data']['token']}"}

    _, seat_id = room_and_seat
    r = book(client, headers, seat_id, f"{day(1)}T10:00:00", f"{day(1)}T11:00:00")
    rid = r.get_json()["data"]["reservationId"]

    r = client.post(f"/api/v1/reservations/{rid}/cancel",
                    headers={**headers, "Idempotency-Key": ik()}, json={})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["status"] == "CANCELLED"
