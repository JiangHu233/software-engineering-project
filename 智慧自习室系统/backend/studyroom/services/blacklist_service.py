from __future__ import annotations

"""黑名单写入与查询（ST-13' 手动加入 / API-21/22/23）。

设计红线（与 credit_service 同款）：黑名单"延长或新建"的写入只有这一处实现
（ensure_entry）；自动违约路径（violation_service）与管理员手动路径（本模块
manual_add）共用，禁止出现第二条进名单实现。
U-8 部分唯一索引兜底：写前先 close_expired，同一用户至多一条未关闭记录。
"""
from datetime import datetime, timedelta

from sqlalchemy import func

from ..core.errors import ApiError, validation_failed
from ..extensions import db
from ..models import Blacklist, ROLE_ADM, ROLE_STU, User, add_audit, add_outbox
from . import credit_service, rule_params
from .timeutil import iso, now


def ensure_entry(user_id: int, *, until: datetime, source: str,
                 triggered_by_violation_id: int | None = None,
                 rule_version: int | None = None) -> tuple[Blacklist, bool]:
    """黑名单写入唯一实现（调用方须已处于写事务内）。

    U-8 写前先关闭已过期行；已有未关闭记录 → 延长 until = MAX(现值, 入参)（Q-09
    裁决 A，不新建第二条）；否则新建（source: AUTO/MANUAL）。
    返回 (记录, 是否新建)。EQ-1 裁决 A：手动进入同样计入 n（entries_in_term 不过滤 source）。
    """
    credit_service.close_expired(user_id)
    active = credit_service.active_blacklist(user_id)
    if active is not None:
        if until > active.blacklist_until:
            active.blacklist_until = until
        db.session.flush()
        return active, False
    row = Blacklist(user_id=user_id, source=source,
                    triggered_by_violation_id=triggered_by_violation_id,
                    blacklist_until=until, rule_version=rule_version)
    db.session.add(row)
    db.session.flush()
    return row, True


def manual_add(user_id: int, *, days: int, reason: str,
               operator_id: int | None = None) -> Blacklist:
    """ST-13' 管理员手动加入（EQ-2 裁决）：
    - 时长由管理员指定天数，不走 blacklist_days(n) 公式，但上限复用 blacklistMaxDays；
    - 已有未关闭记录 → 409 BLACKLIST_ALREADY_ACTIVE（本期不做"延长"操作）；
    - 仅学生账号可加入（黑名单只拦截 STU 预约，对 ADM/OPS 无意义）；
    - 不产生违约记录（F-10：禁止伪造违约），triggered_by_violation_id 恒 NULL。
    调用方须已处于 immediate_transaction 内。
    """
    _, params = rule_params.current()
    max_days = int(params["blacklistMaxDays"])
    if not isinstance(days, int) or isinstance(days, bool) or not (1 <= days <= max_days):
        raise validation_failed({"days": [f"days 必须为 1~{max_days} 的整数"]})
    user = db.session.get(User, user_id)
    if user is None:
        raise ApiError("NOT_FOUND")
    if user.role != ROLE_STU:
        raise validation_failed({"userId": ["仅学生账号可加入黑名单"]})
    active = credit_service.active_blacklist(user_id)
    if active is not None:
        raise ApiError("BLACKLIST_ALREADY_ACTIVE", fields={"until": iso(active.blacklist_until)})

    version = rule_params.current()[0]
    row, _created = ensure_entry(user_id, until=now() + timedelta(days=days),
                                 source="MANUAL", rule_version=version)
    add_outbox("BLACKLIST_ADDED", user_id, {
        "blacklistId": row.id, "source": "MANUAL", "until": iso(row.blacklist_until),
        "operatorId": operator_id,
    })
    add_audit("BLACKLIST_MANUAL_ADD", target_type="user", target_id=user_id,
              reason=reason, rule_version=version, result_code="BLACKLISTED")
    return row


def list_blacklist(*, active_only: bool = True, page: int = 1, page_size: int = 20,
                   at: datetime | None = None) -> tuple[int, list[Blacklist]]:
    """API-21：黑名单列表（activeOnly 默认只看在名单记录）。"""
    at = at or now()
    query = Blacklist.query
    if active_only:
        query = query.filter(Blacklist.released_at.is_(None),
                             Blacklist.revoked_at.is_(None),
                             Blacklist.blacklist_until > at)
    query = query.order_by(Blacklist.created_at.desc(), Blacklist.id.desc())
    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return total, rows


def release(row: Blacklist, *, reason: str,
            operator_id: int | None = None) -> Blacklist:
    """管理员提前解除（API-27，EQ-6 调整：用户裁决提前解封纳入本轮，不等 S3）。

    - 只标记 released_at = now（区别于 T-3 期满的 released_at = blacklist_until），
      读路径按 released_at IS NULL 实时生效，该学生立即可预约（ST-14a 口径）；
    - 不动 revoked_at/revoked_reason（留给 S3 申诉撤销语义，F-10 只标记不删除）；
    - 该次"进入"仍计入 n（entries_in_term 只排除 revoked，EQ-1 裁决一致性）；
    - 留痕：审计 BLACKLIST_MANUAL_RELEASE + outbox BLACKLIST_RELEASED_MANUAL。
    调用方须已处于 immediate_transaction 内。
    """
    if row.released_at is not None or row.revoked_at is not None \
            or row.blacklist_until <= now():
        raise ApiError("BLACKLIST_NOT_ACTIVE",
                       fields={"blacklistId": row.id})
    version = rule_params.current()[0]
    row.released_at = now()
    db.session.flush()
    add_outbox("BLACKLIST_RELEASED_MANUAL", row.user_id, {
        "blacklistId": row.id, "until": iso(row.blacklist_until),
        "operatorId": operator_id,
    })
    add_audit("BLACKLIST_MANUAL_RELEASE", target_type="user", target_id=row.user_id,
              reason=reason, rule_version=version, result_code="RELEASED")
    return row


def history(user_id: int) -> list[Blacklist]:
    """API-23：本人黑名单历史（含已解除/已撤销），按进入时间倒序。"""
    return (Blacklist.query
            .filter(Blacklist.user_id == user_id)
            .order_by(Blacklist.created_at.desc(), Blacklist.id.desc())
            .all())


def entries_in_term_bulk(user_ids: list[int]) -> dict[int, int]:
    """一批用户的学期进入次数（列表页避免逐行 COUNT；口径与 entries_in_term 一致）。"""
    if not user_ids:
        return {}
    term_start = credit_service.term_start()
    rows = (db.session.query(Blacklist.user_id, func.count())
            .filter(Blacklist.user_id.in_(user_ids),
                    Blacklist.created_at >= term_start,
                    Blacklist.revoked_at.is_(None))
            .group_by(Blacklist.user_id).all())
    return dict(rows)
