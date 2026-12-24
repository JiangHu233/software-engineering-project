from __future__ import annotations

"""房间日码的生成/轮换与核验（EFR-03，TASK-EC-01）。

核验是只读快速失败（§5.2 惯例，放锁外）；码为房间级静态值、无并发竞争，
权威不变量仍是签到路径的 BOOKED→CHECKED_IN 条件更新（本服务不参与状态机）。
"""
import secrets

from ..core.errors import ApiError
from ..extensions import db
from ..models import Room, add_audit
from ..models.checkin import CheckinCode
from .timeutil import today

# 去掉 0/O、1/I 等易混淆字符，8 位大写
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_LENGTH = 8


def _new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def issue(room_id: int, *, operator_id: int | None = None) -> tuple[CheckinCode, bool]:
    """生成或轮换当日签到码。调用方须已处于 immediate_transaction 内。
    返回 (记录, 是否为轮换)。"""
    if db.session.get(Room, room_id) is None:
        raise ApiError("NOT_FOUND")
    d = today()
    row = CheckinCode.query.filter_by(room_id=room_id, business_date=d).first()
    rotated = row is not None
    if row is None:
        row = CheckinCode(room_id=room_id, business_date=d)
        db.session.add(row)
    row.code = _new_code()
    row.created_by = operator_id
    db.session.flush()
    add_audit("CHECKIN_CODE_ROTATED" if rotated else "CHECKIN_CODE_ISSUED",
              target_type="room", target_id=room_id)
    return row, rotated


def verify(room_id: int, code: str) -> None:
    """核验当日码：不存在当码行或码不一致 → 422 CHECKIN_CODE_INVALID。"""
    row = CheckinCode.query.filter_by(room_id=room_id, business_date=today()).first()
    if row is None or row.code != (code or "").strip().upper():
        raise ApiError("CHECKIN_CODE_INVALID")
