from __future__ import annotations

"""CLI：flask init-db（建表+基础种子，幂等）/ seed-demo（三个固定演示账号+房间座位）/
seed-dev-data（开发演示使用数据，幂等）/ run-scan（手动触发任务）。

固定演示账号（一条 seed-demo 全部就绪）：
- admin / ADMIN_INITIAL_PASSWORD（默认 admin123）——管理员
- student / student123 ——正常学生
- blacklisted / blacklisted123 ——黑名单学生（走真实违约触发链进入名单）
"""
import click
from flask import Flask, current_app

from .extensions import db
from .models import (Room, Seat, RuleParameter, User, ZoneDictionary)
from .services import rule_params
from .services.timeutil import today


def _seed_base() -> None:
    """基础种子（幂等）：区域字典 + 规则参数 v1 + 初始管理员。"""
    if ZoneDictionary.query.count() == 0:
        db.session.add_all([
            ZoneDictionary(code="A", label="A区", active=True),
            ZoneDictionary(code="B", label="B区", active=True),
            ZoneDictionary(code="SILENT", label="静音区", active=True),
            ZoneDictionary(code="WINDOW", label="靠窗区", active=True),
        ])
    if RuleParameter.query.filter_by(scope="GLOBAL").count() == 0:
        row = RuleParameter(scope="GLOBAL", version=1, created_by=None,
                            reason="初始默认参数（init-db 预置）")
        params = dict(rule_params.DEFAULT_PARAMS)
        params["semesterStart"] = today().replace(month=9, day=1).isoformat()
        row.params = params
        db.session.add(row)
    if User.query.filter_by(role="ADM").count() == 0:
        admin = User(username="admin", display_name="自习室管理员", role="ADM")
        admin.set_password(current_app.config["ADMIN_INITIAL_PASSWORD"])
        db.session.add(admin)
    db.session.commit()


def _seed_demo() -> None:
    """演示数据（幂等）：三个固定演示账号 + 星河自习室 12 座。"""
    _seed_base()
    student = User.query.filter_by(username="student").first()
    if student is None:
        student = User(username="student", display_name="演示学生", role="STU")
        student.set_password("student123")
        db.session.add(student)
        db.session.commit()
    room = Room.query.filter_by(name="星河自习室").first()
    if room is None:
        room = Room(name="星河自习室", location="图书馆 3F · 东区", open_hour=8, close_hour=22)
        db.session.add(room)
        db.session.commit()
        for i in range(1, 13):
            seat = Seat(room_id=room.id, label=f"A{i:02d}",
                        zone="A区" if i % 2 else "靠窗区", state="AVAILABLE")
            seat.features = ["靠窗", "电源"] if i % 2 else ["安静区", "电源"]
            db.session.add(seat)
        db.session.commit()
    _seed_blacklist_demo_user()


def _seed_blacklist_demo_user() -> None:
    """固定黑名单演示账号（幂等）：blacklisted / blacklisted123。

    走真实违约触发链：3 条过去预约逐条 record_violation(NO_SHOW)，第 3 次达阈值
    自动进名单（ST-13）——禁止手插 Blacklist/Violation 行（与生产判定链一致）。
    """
    if User.query.filter_by(username="blacklisted").first() is not None:
        return
    from datetime import datetime, timedelta

    from .core.db_txn import immediate_transaction
    from .models import Reservation
    from .services import violation_service

    user = User(username="blacklisted", display_name="黑名单演示学生", role="STU")
    user.set_password("blacklisted123")
    db.session.add(user)
    db.session.commit()

    room = Room.query.filter_by(name="星河自习室").first()
    seat = Seat.query.filter_by(room_id=room.id).first() if room else None
    if seat is None:
        raise click.ClickException("未找到星河自习室座位，请先执行 flask seed-demo。")

    for i in range(1, 4):
        starts_at = (datetime.now() - timedelta(days=i)).replace(
            hour=8, minute=0, second=0, microsecond=0)
        res = Reservation(user_id=user.id, seat_id=seat.id,
                          starts_at=starts_at, ends_at=starts_at + timedelta(hours=2),
                          status="BOOKED")
        with immediate_transaction():
            db.session.add(res)
            db.session.flush()
            violation_service.record_violation(res, "NO_SHOW", on_duplicate="skip")


def _seed_dev_data() -> None:
    """开发/演示环境使用数据（幂等）：过去 14 天历史使用 + 今日"正在使用" + 明日预约。

    - 背景数据由 5 个演示学生（dev01~dev05 / devpass123）产生，不污染三个固定账号的
      个人记录；随机数固定种子，同库重建可复现（对齐 TC-E2E-00 合成数据思想）。
    - 违约（NO_SHOW / EARLY_LEAVE）一律经 record_violation 真实触发链写入，
      背景学生达阈值会自然进入名单，保证管理台"黑名单管理"表有 AUTO 记录可展示。
    """
    import random
    from datetime import datetime, timedelta

    from .core.db_txn import immediate_transaction
    from .models import Blacklist, Reservation, SeatOccupancy, Violation
    from .services import violation_service

    _seed_demo()
    random.seed(20261217)  # 固定种子：可重复生成

    for i in range(1, 6):
        username = f"dev{i:02d}"
        if User.query.filter_by(username=username).first() is None:
            u = User(username=username, display_name=f"演示学生{i:02d}", role="STU")
            u.set_password("devpass123")
            db.session.add(u)
    db.session.commit()
    devs = (User.query.filter(User.username.like("dev%"))
            .order_by(User.username).all())
    student = User.query.filter_by(username="student").first()
    room = Room.query.filter_by(name="星河自习室").first()
    seats = Seat.query.filter_by(room_id=room.id).order_by(Seat.id).all()

    if Reservation.query.filter(Reservation.user_id.in_([d.id for d in devs])).first():
        click.echo("开发演示数据已存在，跳过。如需重新生成：删除 instance/studyroom.db 后"
                   "依次执行 init-db → seed-demo → seed-dev-data。")
        return

    today0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    close_h = room.close_hour
    occupied: set[tuple[int, datetime]] = set()  # (seat_id, slot_start) 防网格冲突（U-1）
    user_slots: set[tuple[int, datetime]] = set()  # (user_id, slot_start) 防本人重叠

    # 预载库中既有占用与用户有效时段：生成器可在旧数据之上追加（幂等运行中断后重跑安全）
    for seat_id, slot in db.session.query(SeatOccupancy.seat_id,
                                          SeatOccupancy.slot_start).all():
        occupied.add((seat_id, slot))
    for uid, sa, ea in (db.session.query(Reservation.user_id, Reservation.starts_at,
                                         Reservation.ends_at)
                        .filter(Reservation.status.in_(("BOOKED", "CHECKED_IN"))).all()):
        cur = sa
        while cur < ea:
            user_slots.add((uid, cur))
            cur += timedelta(hours=1)

    def _slots_free(seat_id: int, start, end) -> bool:
        cur = start
        while cur < end:
            if (seat_id, cur) in occupied:
                return False
            cur += timedelta(hours=1)
        return True

    def _user_free(user_id: int, start, end) -> bool:
        cur = start
        while cur < end:
            if (user_id, cur) in user_slots:
                return False
            cur += timedelta(hours=1)
        return True

    def _mark(seat_id: int, start, end) -> None:
        cur = start
        while cur < end:
            occupied.add((seat_id, cur))
            cur += timedelta(hours=1)

    def _mark_user(user_id: int, start, end) -> None:
        cur = start
        while cur < end:
            user_slots.add((user_id, cur))
            cur += timedelta(hours=1)

    def _make(user, seat, start, end, status, *, ci=None, co=None,
              cancelled=False, with_occupancy=False):
        with immediate_transaction():
            r = Reservation(user_id=user.id, seat_id=seat.id, starts_at=start,
                            ends_at=end, status=status)
            if ci is not None:
                r.checked_in_at = ci
            if co is not None:
                r.checked_out_at = co
            if cancelled:
                r.cancelled_at = start - timedelta(hours=2)
                r.cancel_reason = "演示数据：行程变动取消"
            db.session.add(r)
            db.session.flush()
            if with_occupancy:  # 仅有效占用（BOOKED/CHECKED_IN）落占用表；历史行按真实口径不存在
                cur = start
                while cur < end:
                    db.session.add(SeatOccupancy(seat_id=seat.id, reservation_id=r.id,
                                                 slot_start=cur))
                    cur += timedelta(hours=1)
            db.session.flush()
            return r

    def _rand_slot():
        # 双峰时段权重：上午 10-11 点、下午 14-15 点为高峰（像真实自习室曲线）
        hour_weights = {8: 1, 9: 2, 10: 4, 11: 4, 12: 2, 13: 3, 14: 4, 15: 4,
                        16: 3, 17: 3, 18: 2, 19: 2, 20: 1, 21: 1}
        hours = list(range(room.open_hour, close_h))
        weights = [hour_weights.get(h, 2) for h in hours]
        h = random.choices(hours, weights=weights, k=1)[0]
        span = random.choice((1, 2, 2, 3, 3))
        while h + span > close_h:
            span -= 1
        return h, max(span, 1)

    # ① 过去 14 天历史使用（统计页 / 违约预约表的数据来源；每日 26~40 条，双峰分布）
    for day_offset in range(14, 0, -1):
        base = today0 - timedelta(days=day_offset)
        for _ in range(random.randint(26, 40)):
            seat = random.choice(seats)
            h, span = _rand_slot()
            start = base.replace(hour=h)
            end = start + timedelta(hours=span)
            if not _slots_free(seat.id, start, end):
                continue
            roll = random.random()
            if roll < 0.15:  # 取消：真实流会释放占用，不标记网格
                _make(random.choice(devs), seat, start, end, "CANCELLED", cancelled=True)
                continue
            _mark(seat.id, start, end)
            user = random.choice(devs)
            if roll < 0.28:  # 超时未签到：真实触发链 → NO_SHOW（累计可自然进名单）
                with immediate_transaction():
                    r = Reservation(user_id=user.id, seat_id=seat.id, starts_at=start,
                                    ends_at=end, status="BOOKED")
                    db.session.add(r)
                    db.session.flush()
                    violation_service.record_violation(r, "NO_SHOW", on_duplicate="skip")
            elif roll < 0.38:  # 早退：实际签退早于结束 35~90 分钟（越过 D-8 阈值）
                ci = start + timedelta(minutes=random.randint(0, 10))
                leave = end - timedelta(minutes=random.randint(35, 90))
                if leave <= ci:
                    leave = ci + timedelta(minutes=20)
                r = _make(user, seat, start, end, "COMPLETED", ci=ci, co=leave)
                with immediate_transaction():
                    fresh = db.session.get(Reservation, r.id)
                    violation_service.record_violation(fresh, "EARLY_LEAVE",
                                                       set_status=False, release_all=False,
                                                       on_duplicate="skip")
            else:  # 正常使用：到场 0~10 分钟，7 成提前一小会儿签退
                ci = start + timedelta(minutes=random.randint(0, 10))
                co = (end - timedelta(minutes=random.randint(0, 12))
                      if random.random() < 0.7 else end)
                _make(user, seat, start, end, "COMPLETED", ci=ci, co=co)

    # ② 今天：3 条"正在使用"（管理台实时看板/在用表有内容；深夜时段自动跳过）
    now = datetime.now()
    if room.open_hour <= now.hour < close_h:
        start = today0.replace(hour=now.hour)
        made = 0
        for idx, dev in enumerate(devs):
            if made >= 3:
                break
            seat = seats[(idx * 3) % len(seats)]
            end = min(start + timedelta(hours=random.choice((1, 2))),
                      today0.replace(hour=close_h))
            if end <= start or not _slots_free(seat.id, start, end) \
                    or not _user_free(dev.id, start, end):
                continue
            _mark(seat.id, start, end)
            _mark_user(dev.id, start, end)
            _make(dev, seat, start, end, "CHECKED_IN",
                  ci=min(start + timedelta(seconds=random.randint(20, 600)), now),
                  with_occupancy=True)
            made += 1

    # ②b 今天：给 student 一条当前小时的 BOOKED（学生端"签到"入口立即可演示；
    #     当前时刻在签到窗口内时可直接走完整签到流程）
    if room.open_hour <= now.hour < close_h:
        start = today0.replace(hour=now.hour)
        end = min(start + timedelta(hours=1), today0.replace(hour=close_h))
        seat = seats[5 % len(seats)]
        if end > start and _slots_free(seat.id, start, end) \
                and _user_free(student.id, start, end):
            _mark(seat.id, start, end)
            _mark_user(student.id, start, end)
            _make(student, seat, start, end, "BOOKED", with_occupancy=True)

    # ③ 明天：未来预约（student 的"我的预约"与座位网格有 BOOKED 内容）
    tomorrow = today0 + timedelta(days=1)
    plan = [(student, 10, 2), (devs[0], 14, 1), (devs[1], 15, 2)]
    for user, h, span in plan:
        start = tomorrow.replace(hour=h)
        end = start + timedelta(hours=span)
        if not _user_free(user.id, start, end):
            continue  # 该用户明天已有预约（如上次运行残留），跳过不重复
        for seat in seats:
            if _slots_free(seat.id, start, end):
                _mark(seat.id, start, end)
                _make(user, seat, start, end, "BOOKED", with_occupancy=True)
                break

    # ④ 保证黑名单表有 ≥2 条 AUTO 记录（blacklisted + 背景），便于管理台展示
    if Blacklist.query.filter(Blacklist.source == "AUTO").count() < 2:
        dev = devs[-1]
        for i in (15, 16, 17):
            start = (today0 - timedelta(days=i)).replace(hour=9)
            end = start + timedelta(hours=1)
            for seat in seats[1:4]:
                if _slots_free(seat.id, start, end):
                    _mark(seat.id, start, end)
                    with immediate_transaction():
                        r = Reservation(user_id=dev.id, seat_id=seat.id,
                                        starts_at=start, ends_at=end, status="BOOKED")
                        db.session.add(r)
                        db.session.flush()
                        violation_service.record_violation(r, "NO_SHOW", on_duplicate="skip")
                    break

    click.echo(f"开发演示数据已生成：预约 {Reservation.query.count()} 条、"
               f"违约 {Violation.query.count()} 条、黑名单 {Blacklist.query.count()} 条。")
    click.echo("固定演示账号：admin（管理员）、student/student123（正常学生）、"
               "blacklisted/blacklisted123（黑名单学生）；背景账号：dev01~dev05 / devpass123。")


def register(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command():
        """建全部表 + 基础种子（区域字典/规则参数 v1/初始 admin）。"""
        db.create_all()
        _seed_base()
        pwd_hint = current_app.config["ADMIN_INITIAL_PASSWORD"]
        click.echo(f"数据库已初始化。初始管理员：admin（密码来自 ADMIN_INITIAL_PASSWORD，当前值 {pwd_hint}）")

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """三个固定演示账号（admin/student/blacklisted）+ 星河自习室 12 座（幂等）。"""
        db.create_all()
        _seed_demo()
        click.echo("演示数据已写入：admin（管理员）、student/student123（正常学生）、"
                   "blacklisted/blacklisted123（黑名单学生）、星河自习室 12 座。")

    @app.cli.command("seed-blacklist-demo")
    def seed_blacklist_demo_command():
        """黑名单演示账号（幂等）：已并入 seed-demo，此命令保留便于单独触发/验证。"""
        existed = User.query.filter_by(username="blacklisted").first() is not None
        db.create_all()
        _seed_demo()
        if existed:
            click.echo("演示账号 blacklisted 已存在，跳过创建。")
        else:
            click.echo("黑名单演示账号就绪：blacklisted / blacklisted123（学期违约 3 分，在名单中）。")

    @app.cli.command("seed-dev-data")
    def seed_dev_data_command():
        """开发/演示环境使用数据（幂等）：14 天历史 + 今日在用 + 明日预约。

        背景账号 dev01~dev05 产生使用量；随机固定种子可复现；
        违约走真实触发链；仅用于开发与演示环境。
        """
        db.create_all()
        _seed_dev_data()

    @app.cli.command("run-scan")
    @click.option("--task", type=click.Choice(["all", "T-1", "T-2", "T-3", "T-4"]),
                  default="all", help="要触发的任务")
    def run_scan_command(task: str):
        """手动触发定时任务（演示与排障；与调度器同一批幂等实现）。"""
        from .tasks.scan_timeouts import scan_no_checkout, scan_no_show
        from .tasks.blacklist_expire import expire_blacklists
        from .tasks.semester_reminder import semester_reminder
        results = {}
        if task in ("all", "T-1"):
            results["T-1"] = scan_no_show()
        if task in ("all", "T-2"):
            results["T-2"] = scan_no_checkout()
        if task in ("all", "T-3"):
            results["T-3"] = expire_blacklists()
        if task in ("all", "T-4"):
            results["T-4"] = semester_reminder()
        click.echo(str(results))
