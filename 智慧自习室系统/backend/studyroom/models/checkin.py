from __future__ import annotations

from ..extensions import db
from .base import TimestampMixin


class CheckinCode(db.Model, TimestampMixin):
    """房间当日到场签到码（EFR-03 / EQ-4 裁决：GLOBAL 开关默认 OFF）。

    U-9：每房间每日一条；"轮换"= 更新该行 code（旧码立即失效）。
    码为房间级静态值：同房间同学可见属已知局限（课程范围接受，《演化分析》§3.3）。
    """
    __tablename__ = "checkin_code"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=False, index=True)
    business_date = db.Column(db.Date, nullable=False)
    code = db.Column(db.String(12), nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"))

    __table_args__ = (
        db.UniqueConstraint("room_id", "business_date", name="u9_checkin_code"),
    )
