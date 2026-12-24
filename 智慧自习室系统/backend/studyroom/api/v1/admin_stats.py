from __future__ import annotations

"""API-26 管理员：按时段上座率统计（§4.27，演化 FR-31 子项 / TASK-ED-01）。"""
from flask import request

from ...core.auth import login_required
from ...core.responses import ok
from ...services import stats_service
from ...services.timeutil import today
from .. import api_bp


@api_bp.get("/admin/stats/occupancy")
@login_required(roles=["ADM"])
def occupancy_stats():
    """按日期（默认当天）、可选房间返回小时粒度上座率（口径 KQ-13/C-8）。

    纯只读聚合；date 非法由 parse_date → 400 VALIDATION_FAILED。
    """
    date_str = request.args.get("date") or today().strftime("%Y-%m-%d")
    room_id = request.args.get("roomId", type=int)
    return ok(stats_service.occupancy_by_hour(date_str, room_id))
