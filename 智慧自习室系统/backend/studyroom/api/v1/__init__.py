"""API v1 路由模块：导入即向 api_bp 注册（§4 各接口契约的实现入口）。"""
from . import (admin_blacklist, admin_reservations, admin_rooms, admin_seats,
               admin_stats, admin_users,  # noqa: F401
               auth, me, ops, reservations, rooms, rule_params, seats)
