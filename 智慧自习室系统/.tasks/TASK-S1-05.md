任务编号/名称：TASK-S1-05 / 契约公共层：错误码字典与统一错误响应
负责人/审查人：开发A / 待填
关联阶段、需求、ADR、接口和测试：S1；NFR-01、NFR-06、NFR-07、NFR-09；ADR-12；
                                  《接口说明书》v1.1.1 §3.1（统一响应包）、§3.4（错误码字典，27 条）；
                                  被 §4 全部接口引用；验证见本卡"必执行测试"
目标：把 §3.4 的 27 条错误码落成代码中的唯一字典，并提供生成 §3.1 错误包
      `{"error":{"code","message","fields"?,"rule"?,"requestId"}}` 的纯函数；
      后续模块不得再手写错误码字符串。
输入基线：《接口说明书》v1.1.1 §3.1、§3.4
允许修改：`backend/app/contracts/errors.py`（新建）、`backend/tests/contracts/test_errors.py`（新建）
禁止修改：不得增删、改名或改变错误码的 HTTP 状态与 `rule` 映射；不得引入 Flask/DB 依赖；
          不得让 `message` 含内部字段名、SQL、堆栈；不得修改其他模块
前置依赖：无（`backend/` 空骨架已由分发人建好，见 `.tasks/README.md`）
事务、权限、幂等约束：
  - `ERRORS`：`code -> ErrorSpec(http, rule, message)`，逐字覆盖 §3.4 全表，不多不少；
    `message` 取 §3.4"语义"列的精简中文（可加句号），不得改变含义
  - `error_payload(code, message=None, fields=None, rule=None, request_id=...)`
    返回 `(payload, http)`；`payload` 顶层只有 `error` 一个键
  - `fields` 为空时不输出该键；`rule` 未显式传入时取字典映射值；`requestId` 必须输出
  - 未知 `code` 抛 `KeyError`，禁止运行时自造新码
必执行测试：
  1) `ERRORS` 键集合与 §3.4 固定清单完全相等（防漏、防多）
  2) 抽查状态码与 rule：VALIDATION_FAILED=400、SLOT_TAKEN=409、BLACKLISTED=422、
     RATE_LIMITED=429、INTERNAL_ERROR=500
  3) 未知 code → `KeyError`
  4) `error_payload` 正常 / 仅必填 / 带 fields 三种形态：键名正确、可选键按约定省略
完成标准：pytest 全绿（工作目录 `backend/`，运行 `python -m pytest tests/contracts/test_errors.py -q`）；
          模块可独立 import（不依赖 Flask/DB）；diff 经第二人快速审查；测试输出贴 PR/Issue
停止条件：若发现 §3.4 与 §4 引用的错误码不一致，先记录差异并反馈，不自行增补或改名
状态：已分发（开发A）
