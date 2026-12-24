from __future__ import annotations

"""API-21 管理员黑名单列表 / API-22 管理员手动加入黑名单（§4.22/4.23，演化 EFR-01）。

写接口走幂等键协议（§3.7）；手动加入与自动进名单共用 blacklist_service.ensure_entry。
"""
from flask import g

from ...core import idempotency
from ...core.auth import login_required
from ...core.db_txn import immediate_transaction
from ...core.errors import ApiError
from ...core.pagination import parse_pagination
from ...core.responses import created, ok, page_meta
from ...schemas.common import field_int, field_str, get_json, query_bool
from ...services import blacklist_service, credit_service
from ...services.timeutil import iso, now
from .. import api_bp


def _row_payload(row, user_by_id: dict, entries_by_user: dict) -> dict:
    active = (row.released_at is None and row.revoked_at is None
              and row.blacklist_until > now())
    return {
        "blacklistId": row.id,
        "userId": row.user_id,
        "username": getattr(user_by_id.get(row.user_id), "username", None),
        "displayName": getattr(user_by_id.get(row.user_id), "display_name", None),
        "source": row.source,
        "enteredAt": iso(row.created_at),
        "until": iso(row.blacklist_until),
        "releasedAt": iso(row.released_at),
        "revokedAt": iso(row.revoked_at),
        "active": active,
        "triggeredByViolationId": row.triggered_by_violation_id,
        "entriesInTerm": entries_by_user.get(row.user_id, 0),
    }


@api_bp.get("/admin/blacklist")
@login_required(roles=["ADM"])
def blacklist_list():
    page, page_size = parse_pagination()
    active_only = query_bool("activeOnly")
    if active_only is None:
        active_only = True  # 默认只看在名单记录（FR-29 查询半边）

    total, rows = blacklist_service.list_blacklist(
        active_only=active_only, page=page, page_size=page_size)
    user_ids = {r.user_id for r in rows}
    user_by_id = {}
    if user_ids:
        from ...models import User
        user_by_id = {u.id: u for u in User.query.filter(User.id.in_(user_ids)).all()}
    entries_by_user = blacklist_service.entries_in_term_bulk(list(user_ids))
    items = [_row_payload(r, user_by_id, entries_by_user) for r in rows]
    return ok({"items": items}, meta=page_meta(page, page_size, total,
                                               activeOnly=active_only))


@api_bp.post("/admin/blacklist")
@login_required(roles=["ADM"])
def blacklist_add():
    key, body_hash = idempotency.require_key()
    replay = idempotency.precheck(g.user.id, key, body_hash)
    if replay is not None:
        return replay

    body = get_json()
    user_id = field_int(body, "userId", required=True)
    days = field_int(body, "days", required=True, lo=1)
    reason = field_str(body, "reason", max_len=200)
    if not reason:
        raise ApiError("REASON_REQUIRED")

    with immediate_transaction():
        idempotency.register(key, body_hash)
        row = blacklist_service.manual_add(user_id, days=days, reason=reason,
                                           operator_id=g.user.id)
        envelope = {"data": {
            "blacklistId": row.id,
            "userId": row.user_id,
            "source": row.source,
            "enteredAt": iso(row.created_at),
            "until": iso(row.blacklist_until),
            "entriesInTerm": credit_service.entries_in_term(row.user_id),
        }, "meta": {"requestId": getattr(g, "request_id", None)}}
        idempotency.finish(201, envelope)
    return created(envelope["data"], "/api/v1/admin/blacklist")


@api_bp.post("/admin/blacklist/<int:blacklist_id>/release")
@login_required(roles=["ADM"])
def blacklist_release(blacklist_id: int):
    """API-27：管理员提前解除黑名单（EFR-04，EQ-6 调整裁决：提前解封纳入本轮）。

    解除后该学生立即可预约（读路径实时判定）；本次进入仍计入学期次数 n；
    审计 + outbox 留痕；重复解除/已期满 → 409 BLACKLIST_NOT_ACTIVE。
    """
    key, body_hash = idempotency.require_key()
    replay = idempotency.precheck(g.user.id, key, body_hash)
    if replay is not None:
        return replay

    from ...extensions import db
    from ...models import Blacklist
    row = db.session.get(Blacklist, blacklist_id)
    if row is None:
        raise ApiError("NOT_FOUND")

    body = get_json()
    reason = field_str(body, "reason", max_len=200)
    if not reason:
        raise ApiError("REASON_REQUIRED")

    with immediate_transaction():
        idempotency.register(key, body_hash)
        row = blacklist_service.release(row, reason=reason, operator_id=g.user.id)
        envelope = {"data": {
            "blacklistId": row.id,
            "userId": row.user_id,
            "until": iso(row.blacklist_until),
            "releasedAt": iso(row.released_at),
            "active": False,
        }, "meta": {"requestId": getattr(g, "request_id", None)}}
        idempotency.finish(200, envelope)
    return ok(envelope["data"])
