from __future__ import annotations

"""自习室列表（前端页面支撑接口）：STU 仅见开放房间，ADM 见全部。

只读聚合：seatCount 按房间一次分组统计；不含任何座位明细与占用者字段（PS-01/NFR-08）。
"""
from flask import g

from sqlalchemy import func

from ...core.auth import login_required
from ...core.responses import ok
from ...extensions import db
from ...models import Room, Seat
from .. import api_bp


@api_bp.get("/rooms")
@login_required(roles=["STU", "ADM"])
def list_rooms():
    query = Room.query
    if g.user.role != "ADM":  # 学生端只见开放房间；管理端需要看到停用项以便恢复
        query = query.filter(Room.active.is_(True))
    rooms = query.order_by(Room.id.asc()).all()

    counts = dict(
        db.session.query(Seat.room_id, func.count(Seat.id))
        .filter(Seat.room_id.in_([r.id for r in rooms] or [0]))
        .group_by(Seat.room_id)
        .all()
    )
    items = [{
        "roomId": room.id,
        "name": room.name,
        "location": room.location,
        "openHour": room.open_hour,
        "closeHour": room.close_hour,
        "active": room.active,
        "seatCount": counts.get(room.id, 0),
    } for room in rooms]
    return ok({"items": items})
