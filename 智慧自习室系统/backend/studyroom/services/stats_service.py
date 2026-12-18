from __future__ import annotations

"""按时段上座率统计（API-26，FR-31"按时段使用量分布"子项，TASK-ED-01）。

口径（KQ-13 已定稿，需求规格说明书 L645）：
- C-8 使用率 = 已使用座位时长 ÷（可用座位数 × 时段总时长）。本函数按 1 小时粒度分桶：
  分子 = 已使用区间 [checked_in_at, checked_out_at 或 ends_at) 与该小时格的重叠时长，
  仅统计 checked_in_at 非空且 status ∈ {CHECKED_IN, COMPLETED}（"已使用"语义：
  NO_SHOW 未签到不计；被违约终止的使用（VIOLATED）无签退时刻，不折算已使用时长）。
- 分母 = 房间"当前" state=AVAILABLE 座位数 × 60 分钟。座位无状态历史表，只能取当前值
  近似（EQ-5 裁决接受并在验收单声明）。
- 补充参考指标 reservedRate（EQ-5 裁决保留）：有效预约格数 ÷ 可用座位数，CANCELLED
  不计——给管理员对照"约了没来"。主口径仍是 occupancyRate（C-8）。

数据源：Reservation 历史。SeatOccupancy 释放即删行不归档（§5.2 设计选择），
不能做历史统计——这是本服务从 Reservation 聚合的原因。
设计约束：业务统计禁止进 ops_metrics（内存计数重启即失），必须查库聚合（G-6）。
"""
from datetime import datetime, time, timedelta

from ..core.errors import ApiError
from ..extensions import db
from ..models import (Reservation, Room, RSV_BOOKED, RSV_CHECKED_IN,
                      RSV_COMPLETED, RSV_VIOLATED, SEAT_AVAILABLE, Seat)
from .timeutil import end_of_day, parse_date

_RESERVED_STATUSES = (RSV_BOOKED, RSV_CHECKED_IN, RSV_COMPLETED, RSV_VIOLATED)
_USED_STATUSES = (RSV_CHECKED_IN, RSV_COMPLETED)


def occupancy_by_hour(date_str: str, room_id: int | None = None) -> dict:
    d = parse_date(date_str, "date")
    day_start = datetime.combine(d, time(0, 0))
    day_end = end_of_day(d)

    if room_id is not None:
        room = db.session.get(Room, room_id)
        if room is None:
            raise ApiError("NOT_FOUND")
        rooms = [room]
    else:
        rooms = Room.query.order_by(Room.id).all()

    rooms_out = []
    for room in rooms:
        available_seats = Seat.query.filter(
            Seat.room_id == room.id, Seat.state == SEAT_AVAILABLE).count()

        # 已使用区间（每房间一次查询，无逐座位循环）
        usage = (db.session.query(Reservation.checked_in_at,
                                  Reservation.checked_out_at,
                                  Reservation.ends_at)
                 .join(Seat, Seat.id == Reservation.seat_id)
                 .filter(Seat.room_id == room.id,
                         Reservation.checked_in_at.isnot(None),
                         Reservation.status.in_(_USED_STATUSES),
                         Reservation.ends_at > day_start,
                         Reservation.starts_at < day_end)
                 .all())
        # 预约占用（reservedRate 参考指标）
        reserved = (db.session.query(Reservation.starts_at, Reservation.ends_at)
                    .join(Seat, Seat.id == Reservation.seat_id)
                    .filter(Seat.room_id == room.id,
                            Reservation.status.in_(_RESERVED_STATUSES),
                            Reservation.ends_at > day_start,
                            Reservation.starts_at < day_end)
                    .all())

        hours = []
        total_used_minutes = 0.0
        for h in range(room.open_hour, room.close_hour):
            slot_lo = day_start + timedelta(hours=h)
            slot_hi = slot_lo + timedelta(hours=1)
            used_seconds = 0.0
            for ci, co, ea in usage:
                start = max(ci, slot_lo)
                end = min(co or ea, slot_hi)
                if end > start:
                    used_seconds += (end - start).total_seconds()
            used_minutes = used_seconds / 60.0
            total_used_minutes += used_minutes

            denom = available_seats * 60  # 分母：可用座位数 × 1 小时
            reserved_count = sum(1 for sa, ea2 in reserved
                                 if sa < slot_hi and ea2 > slot_lo)
            hours.append({
                "hour": h,
                "occupancyRate": round(min(used_minutes / denom, 1.0), 4) if denom else None,
                "reservedRate": (round(min(reserved_count / available_seats, 1.0), 4)
                                 if available_seats else None),
                "reservedSeats": reserved_count,
            })

        open_minutes = (room.close_hour - room.open_hour) * 60
        day_denom = available_seats * open_minutes
        rooms_out.append({
            "roomId": room.id,
            "roomName": room.name,
            "active": room.active,
            "openHour": room.open_hour,
            "closeHour": room.close_hour,
            "availableSeats": available_seats,
            "hours": hours,
            "summary": {
                "dayOccupancyRate": (round(min(total_used_minutes / day_denom, 1.0), 4)
                                     if day_denom else None),
                "usedSeatMinutes": round(total_used_minutes, 1),
            },
        })

    return {"date": d.strftime("%Y-%m-%d"), "rooms": rooms_out}
