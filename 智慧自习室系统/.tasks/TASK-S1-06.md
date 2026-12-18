任务编号/名称：TASK-S1-06 / 契约公共层：分页参数解析与分页 meta
负责人/审查人：开发B / 待填
关联阶段、需求、ADR、接口和测试：S1；NFR-09、NFR-11；《接口说明书》v1.1.1 §3.5（分页/排序/过滤）、
                                  §3.1（成功响应包）；被 API-04/10/12/15/17/20 等列表接口引用；
                                  验证见本卡"必执行测试"
目标：列表接口的 `page`/`pageSize` 解析与 `meta` 构造只有一份实现，
      默认值、上限与报错口径在所有接口一致。
输入基线：《接口说明书》v1.1.1 §3.5
允许修改：`backend/app/contracts/pagination.py`（新建）、`backend/tests/contracts/test_pagination.py`（新建）
禁止修改：不得改变默认值 `page=1`、`pageSize=20`、上限 100；不得静默截断（超限必须报错）；
          不得在解析函数内访问数据库或 Flask `request` 对象；不得修改其他模块
前置依赖：无（`backend/` 空骨架已由分发人建好；不依赖 TASK-S1-05）
事务、权限、幂等约束：
  - `parse_page(args: Mapping[str, str]) -> PageParams(page: int, page_size: int)`
  - `page<1`、`pageSize<1`、`pageSize>100`、非整数 → 抛 `PaginationError(fields={...})`；
    路由层再映射为 `400 VALIDATION_FAILED`（§3.4），本卡不 import `errors.py`
  - 未识别的 query 参数忽略（§3.5），不报错
  - `page_meta(page, page_size, total) -> {"page","pageSize","total","totalPages"}`；
    `totalPages = ceil(total / page_size)`（`total=0` 时为 0）
必执行测试：
  1) 空参数 → `(1, 20)`
  2) 边界 `page=1`、`pageSize=1`、`pageSize=100` 均通过
  3) `page=0`、`pageSize=0`、`pageSize=101`、`page="abc"` 均抛错且 `fields` 带对应字段名
  4) `total=0/1/20/21` → `totalPages=0/1/1/2`
  5) 未知参数 `foo=bar` 不影响解析
完成标准：pytest 全绿（工作目录 `backend/`，运行 `python -m pytest tests/contracts/test_pagination.py -q`）；
          后续列表接口只允许调用该函数（审查点）；测试输出贴 PR/Issue
停止条件：若要求支持文档未定义的参数组合（如只传 `pageSize` 不传 `page`），按默认值补齐并在 PR 说明，
          不新增契约
状态：已分发（开发B）
