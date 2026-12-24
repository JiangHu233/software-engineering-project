任务编号/名称：TASK-S1-07 / 契约公共层：业务时钟与 ISO-8601 时间格式
负责人/审查人：开发C / 待填
关联阶段、需求、ADR、接口和测试：S1；NFR-09、NFR-11、AS-03；《接口说明书》v1.1.1 §3.1（时间/日期/24:00）、
                                  §3.8（业务时钟）、§6.4 R-2；被全部接口引用；验证见本卡"必执行测试"
目标：统一"现在"的唯一来源与时间出入参格式，并给出 `closeHour=24` 的合法表达，
      杜绝各接口自行 `datetime.now()`/`strftime` 造成微秒、时区、24:00 口径漂移。
输入基线：《接口说明书》v1.1.1 §3.1、§3.8、§6.4 R-2
允许修改：`backend/app/contracts/timeutil.py`（新建）、`backend/tests/contracts/test_timeutil.py`（新建）
禁止修改：不得缓存进程启动时刻来模拟 `now`；不得输出时区后缀或微秒；
          不得使用 `T24:00:00`；不得改服务器系统时间；不得修改其他模块
前置依赖：无（`backend/` 空骨架已由分发人建好）
事务、权限、幂等约束：
  - `business_now()`：每次调用返回服务器本地 naive `datetime`；业务判定只能用该函数取"现在"
  - `to_iso(dt) -> "YYYY-MM-DDTHH:MM:SS"`（截断微秒、无时区后缀）
  - `to_date_str(d) -> "YYYY-MM-DD"`
  - `from_iso(s)`：严格解析上述格式；带时区后缀、微秒或 `T24:00:00` → `ValueError`
  - `close_time(day, close_hour)`：`0 <= close_hour <= 24`；`=24` → 次日 `00:00:00`；
    越界 → `ValueError`
必执行测试：
  1) `to_iso(datetime(2026,12,1,9,0,0,123456)) == "2026-12-01T09:00:00"`
  2) `close_time(date(2026,12,1), 24) == datetime(2026,12,2,0,0)`
  3) `close_time(date(2026,12,1), 22) == datetime(2026,12,1,22,0)`
  4) 秒级时间 `from_iso` 与 `to_iso` 往返一致；带时区/微秒/`T24:00:00` → `ValueError`
  5) `close_time` 越界 `-1`、`25` → `ValueError`
完成标准：pytest 全绿（工作目录 `backend/`，运行 `python -m pytest tests/contracts/test_timeutil.py -q`）；
          模块不依赖 Flask/DB；测试输出贴 PR/Issue
停止条件：若团队决定改为 UTC 存储，先反馈再改（当前契约是服务器与数据库同一本地时区，AS-03）
状态：已分发（开发C）
