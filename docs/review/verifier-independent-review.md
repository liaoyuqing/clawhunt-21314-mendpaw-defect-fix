# MendPaw — verifier 独立设计与复核记录

- 角色：由题包交付执行者邀请的独立 verifier 工程师（独立上下文）
- 日期：2026-12-28 至 2026-12-29（Asia/Shanghai）
- verifier 交付位置：`repo/verifier/`（测试在 `verifier/tests/`）
- 复核对象：`repo/starter/`（不修改 starter、reference、alternatives、variants 或其他交付文件）

## 1. 输入范围与独立性声明

设计输入：

- `TASK.md`（原始任务、HTTP 契约、数据模型与迁移契约、AC）；
- `starter/` 初始工程的全部源码、模板、静态文件与 `0001_initial` 迁移；
- 本任务消息中给出的环境变量、账号、运行方式与验收要点；
- 为确认容器/本地环境变量默认值与运行入口，额外查看了仓库根目录的构建/运行清单：`Dockerfile`、`docker-compose.yml`、`requirements.txt`、`requirements.lock`、`requirements-verifier.txt`、`scripts/entrypoint.sh`、`scripts/run_verifier.sh`。仓库根目录不存在 `README.md`。

未读取：

- `reference/`、`alternatives/`、`variants/` 下任何源码、补丁或说明；
- `docs/review/` 中已有的实现者/复核者笔记（写入前确认目标文件不存在）；
- 任何实现者索要的参考解或外部 verifier 笔记。

`verifier/tests/` 不导入 `claims.money`、`claims.services` 等私有模块。唯一在进程内加载 `mendpaw.settings` 的是 `test_query_bounds.py`，它只通过 Django 公开 URL 路由、`django.test.Client.force_login` 与 `CaptureQueriesContext` 统计 SQL。

## 2. 交付文件与用例统计

| 文件 | 内容 |
| --- | --- |
| `verifier/README.md` | 运行方式、环境变量、文件说明 |
| `verifier/tests/conftest.py` | 环境默认值、会话级 dana/rowan/mara 客户端、独立临时批次 fixture（best-effort 清理） |
| `verifier/tests/support.py` | 真实 HTTP/CSRF 登录、JSON POST、DB 查询、金额换算、manage.py 子进程 |
| `verifier/tests/test_legacy.py` | 9 个旧功能回归测试 |
| `verifier/tests/test_money_ledger.py` | 14 个金额/列类型/台账/批次汇总/额度边界测试（含 5 个参数化舍入样例） |
| `verifier/tests/test_migration.py` | 1 个独立临时数据库迁移测试 |
| `verifier/tests/test_concurrency.py` | 2 个并发额度测试（确定性行锁交错、6 线程压力） |
| `verifier/tests/test_permissions_versions.py` | 15 个权限/状态机/版本/并发审核测试 |
| `verifier/tests/test_query_bounds.py` | 2 个 Django 查询上界测试 |
| `verifier/tests/test_review_ui.py` | 2 个 Playwright 视口参数化冲突页测试 |

合计 **45** 个测试：旧功能回归 9 个，新契约 36 个；非 UI 测试 43 个，UI 测试 2 个。

公平性设计要点：

- 测试不绑定参考/替代实现的迁移名（迁移只显式执行 `claims 0001`，然后执行无参数 `migrate`）、私有函数名、模板 class 或响应中的多余字段。
- 临时批次使用随机唯一 code 与独立 PostgreSQL 行，不依赖固定 id、不重置全局 seed；审核/pay 使用当前 `version`（先 GET 或取成功响应的最新值）。
- 金额字段以 JSON 字符串输入；金额比较统一换算到整数分（`ROUND_HALF_UP`），避免 Python 浮点与银行家舍入误差。
- 并发测试使用独立 requests.Session/CSRF 与真实 PostgreSQL 连接；行锁测试只依赖“持有 A 行锁 → A 的 submit 在 pg_stat_activity 中被阻塞”这一确定性事实，不依赖 sleep 碰运气。
- 查询上界测试用 `force_login` 在测量区外构造会话，只统计真实请求的 SQL；数据库计数与新批次数据用独立 psycopg 查询准备/核对。
- 迁移测试只操作随机临时库，固定 `claims 0001` 与最终 `migrate`；临时库名小写合法，`finally` 中终止连接并 `DROP DATABASE IF EXISTS ... WITH (FORCE)`。

## 3. 用例矩阵（AC/缺陷 → 测试）

| 契约/缺陷点 | 测试 | starter 基线 |
| --- | --- | --- |
| 旧功能：登录、role、organization、csrf cookie | `test_legacy.py::test_login_roles_and_me_endpoint` | 通过 |
| 旧功能：诊所建 draft、自有列表、字段齐全 | `test_legacy.py::test_clinic_creates_draft_and_sees_it_in_list` | 通过 |
| 旧功能：单次合法提交与单条 reserve | `test_legacy.py::test_single_submit_creates_one_reserve` | 通过 |
| 旧功能：审核员读取、approve、pay | `test_legacy.py::test_reviewer_reads_approves_and_pays` | 通过 |
| 旧功能：草稿取消 | `test_legacy.py::test_clinic_cancels_draft` | 通过 |
| 旧功能：CSV 表头、附件名、按角色范围、id 升序 | `test_legacy.py::test_csv_export_header_and_role_scope` | 通过 |
| 审核页只列 submitted/approved | `test_legacy.py::test_review_page_lists_only_submitted_and_approved` | 通过 |
| 审核员可取消任意诊所核销单 | `test_legacy.py::test_reviewer_can_cancel_any_clinic` | 通过 |
| 创建核销单字段非法 400 | `test_legacy.py::test_create_claim_validation` | 通过 |
| 金额 HALF_UP：1.005×1、2.675×1、6.665×3、12.35×3、0.01×1 | `test_money_ledger.py::test_round_half_up_samples_api_and_db[...]` | 3 通过 / 2 失败（1.005×1、2.675×1） |
| numeric(10,3)/numeric(12,2) 与 version 列 | `test_money_ledger.py::test_numeric_column_types_and_version_column` | 失败 |
| 提交写唯一 reserve、金额为负且等于 -amount | `test_money_ledger.py::test_submit_writes_exactly_one_negative_reserve` | 失败 |
| 驳回写唯一 release、正数、批次台账归零 | `test_money_ledger.py::test_reject_writes_one_positive_release_and_balances_batch` | 失败 |
| approved/paid 不释放 | `test_money_ledger.py::test_approved_and_paid_do_not_release_reserve` | 失败 |
| 占用单取消写 release；重复取消 200、version 不增、仍一条 release、sum=0 | `test_money_ledger.py::test_cancel_occupied_claim_writes_release_once_and_repeat_is_idempotent` | 失败 |
| 草稿取消不写台账 | `test_money_ledger.py::test_draft_cancel_writes_no_ledger` | 通过 |
| paid 取消 409 invalid_transition 且数据不变 | `test_money_ledger.py::test_paid_cancel_conflict_changes_nothing` | 失败 |
| 批次 used/remaining 只统计占用状态，API/DB/台账一致 | `test_money_ledger.py::test_batch_usage_counts_only_occupied_statuses_and_matches_db` | 失败 |
| 恰好用尽成功、超 1 分 409 且版本/台账不变 | `test_money_ledger.py::test_quota_allows_exact_exhaustion_and_rejects_one_cent_over` | 通过 |
| 旧浮点库从 0001 升级到最新：列类型、回填、台账、version、唯一性 | `test_migration.py::test_legacy_float_rows_and_ledger_are_migrated_and_constrained` | 失败（断言失败，setup/迁移成功） |
| 确定性行锁交错：恰一成功一 quota_exceeded | `test_concurrency.py::test_row_lock_interleaving_prevents_quota_overrun` | 失败 |
| 6 线程压力：恰 3 成功 3 拒、总额 3000、台账一致 | `test_concurrency.py::test_parallel_pressure_six_threads_exactly_fill_three_thousand` | 失败 |
| 未登录 API 401 JSON | `test_permissions_versions.py::test_unauthenticated_api_calls_return_401_json` | 通过 |
| 跨诊所 GET/submit/cancel 404，数据不变 | `test_permissions_versions.py::test_cross_clinic_read_submit_cancel_returns_404` | 失败 |
| 列表/CSV 按角色范围；审核员列表含两家且升序 | `test_permissions_versions.py::test_list_and_csv_are_scoped_by_role` | 通过 |
| 诊所 review/pay/ledger 403 且不改数据 | `test_permissions_versions.py::test_clinic_cannot_review_pay_or_read_ledger` | 通过 |
| 审核员不能建单/提交 | `test_permissions_versions.py::test_reviewer_cannot_create_or_submit` | 通过 |
| draft 上 review → 409 invalid_transition + current，数据不变 | `test_permissions_versions.py::test_review_on_draft_returns_409_invalid_transition` | 失败 |
| submitted 上 pay → 409 invalid_transition + current | `test_permissions_versions.py::test_pay_on_submitted_returns_409_invalid_transition` | 失败 |
| 驳回释放一次、version +1、批次占用归零 | `test_permissions_versions.py::test_reject_releases_once_and_increments_version` | 失败 |
| rejected 上 pay → 409 invalid_transition | `test_permissions_versions.py::test_pay_after_reject_returns_409_invalid_transition` | 失败 |
| 非法 decision → 409 invalid_transition | `test_permissions_versions.py::test_invalid_review_decision_returns_409_invalid_transition` | 通过 |
| 非 draft submit → 409 invalid_transition | `test_permissions_versions.py::test_submit_non_draft_returns_409_invalid_transition` | 通过 |
| 过期 version 的 review → 409 version_conflict + current，DB/台账不变 | `test_permissions_versions.py::test_stale_review_version_returns_conflict_and_keeps_data` | 失败 |
| 过期 version 的 pay → 409 version_conflict + current，DB 不变 | `test_permissions_versions.py::test_stale_pay_version_returns_conflict_and_keeps_data` | 失败 |
| create/submit/review/pay/cancel 的 version 递增与幂等不递增 | `test_permissions_versions.py::test_version_increments_on_valid_transitions_and_not_on_idempotent_actions` | 失败 |
| 同 version 并发审核：恰一个 200、一个 409 version_conflict | `test_permissions_versions.py::test_concurrent_review_with_same_version_only_one_succeeds` | 失败 |
| `GET /api/claims/?page=1&page_size=5`：分页正确且 SQL ≤ 10 | `test_query_bounds.py::test_claims_list_paginates_and_uses_bounded_sql` | 失败 |
| `GET /api/batches/`：值正确且 SQL ≤ 6 | `test_query_bounds.py::test_batches_list_uses_bounded_sql_and_consistent_totals` | 失败 |
| 1280×800 冲突页：409、通知 role=alert、文本、最新状态、保留 note、焦点、不重放 | `test_review_ui.py::test_stale_review_page_shows_conflict_and_preserves_note_focus[desktop-1280x800]` | 失败 |
| 390×844 同上，且通知/文本域在视口内可操作 | `test_review_ui.py::test_stale_review_page_shows_conflict_and_preserves_note_focus[mobile-390x844]` | 失败 |

## 4. 实际本地运行记录（starter）

### 4.1 环境

- Windows；本地 venv：Python 3.11.9（容器目标为 Python 3.12，本地未用 3.12）；
- pytest 8.3.4、Django 5.1.15、psycopg 3.3.11、requests 2.32.3、playwright 1.49.1；
- PostgreSQL 16 容器 `mendpaw-dev-db`，本机数据库端口 35436，用户 `mendpaw`（superuser + createdb）；
- 新建独立库 `mendpaw_verify`，对 `repo/starter` 执行 `manage.py migrate --noinput` 与 `manage.py seed_demo`；
- 在本机 HTTP 端口 18081 启动 `manage.py runserver --noreload`（Django 多线程开发服务器；不是 gunicorn）；
- 环境变量：`BASE_URL=http://host:18081`、`TARGET_APP=...\repo\starter`、`TARGET_PYTHON=...\.venv\Scripts\python.exe`、`DB_HOST=host`、`DB_PORT=35436`、`DB_NAME=mendpaw_verify`、`DB_USER=mendpaw`、`DJANGO_SETTINGS_MODULE=mendpaw.settings`、`DJANGO_ALLOWED_HOSTS=testserver,host`、`PYTHONDONTWRITEBYTECODE=1`（`host` 指本机测试服务名）。
- 本地 pytest 全局配置会隐藏最终汇总行且带无关 asyncio 配置警告，因此本地命令加 `-o addopts=` 仅为显示合计；未改动 verifier 语义。

### 4.2 命令与实际结果

旧功能回归：

```text
pytest -o addopts= -p no:cacheprovider -q --tb=line verifier/tests/test_legacy.py
→ 9 passed, 3 warnings in 12.71s
```

非 UI 全量（starter 基线，最终一轮）：

```text
pytest -o addopts= -p no:cacheprovider -q --tb=line --ignore=verifier/tests/test_review_ui.py verifier/tests
→ 23 failed, 20 passed, 5 warnings in 46.86s
```

UI（starter 基线）：

```text
$env:PLAYWRIGHT_CHROMIUM_EXECUTABLE='本机 Chromium 可执行文件'  # 指向本机浏览器，容器内无需设置
pytest -o addopts= -p no:cacheprovider -q --tb=short verifier/tests/test_review_ui.py
→ 2 failed（FF）
  desktop-1280x800: stale review form POST must return HTTP 409, got 302
  mobile-390x844:  stale review form POST must return HTTP 409, got 302
```

说明：本地 Playwright 1.49.1 期望的 Chromium revision（chromium-1148）不在本机缓存中；为完成真实浏览器自测，使用本地已有的 `chromium-1194` 通过 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指定可执行文件。容器镜像会安装匹配的 Chromium，届时无需该变量。**未在本地一次性运行包含 UI 的全量 pytest；也未运行容器 Docker 构建/gunicorn 环境。**

合计（由上述两轮相加）：starter 上 45 个测试中 **20 通过、25 失败**；其中旧功能 9/9 通过，新契约 36 个中 11 个通过、25 个失败。starter 并非每个新契约断言都失败，部分行为（未登录 401、角色 403、列表/CSV 范围、非法 decision、非 draft submit、草稿取消无台账、恰好用尽额度等）旧工程已满足，这是正常的；所有目标缺陷类别都有至少一条真实失败。

### 4.3 starter 真实失败断言摘要

- 金额/台账（money，14 个中 9 失败）：
  - `1.005x1: API amount_cents 100 != 101`；`2.675x1: API amount_cents 267 != 268`；
  - 列类型实际为 `double precision`，且 `claims_claim.version` 列不存在；
  - 驳回后仅 1 条 reserve，没有 release；
  - 重复取消后台账出现 2 条 release（reserve + release + release），version 断言也无法满足；
  - paid 取消返回 200 `cancelled`，不是 409；
  - 批次 `used_cents=2700 != 2701`（1.005 样例少 1 分）。
- 迁移（1 个失败，setup 与两次 `migrate` 均成功，失败在最终断言）：
  - 三个金额列仍是 `double precision`；
  - 旧单 9001/9002/9003/9006 金额仍为 100/267/1999/267 分而不是 101/268/2000/268；所有旧单缺少 `version`；
  - 9001/9002/9003/9006 的 ledger 金额未重算；批次台账和 -2367 ≠ -2370；
  - 数据库接受了重复 `(claim_id=9001, kind=reserve)` 的台账插入（唯一性未生效）。
- 并发（2 个失败）：
  - 行锁交错：A/B 两个 submit 都返回 200（`Counter({200: 2})`），不是一 200 一 409；
  - 6 线程压力：6 个都返回 200（应为 3×200 + 3×409）。
- 权限/版本（15 个中 9 失败）：
  - 跨机构 GET/submit/cancel 对别家诊所单返回 200；
  - review on draft 返回 200（状态被改成 approved）；
  - pay on submitted / pay on rejected 均返回 200（被改成 paid）；
  - 驳回不递增 version（断言 `rejected["version"] == base_version + 1` 失败）；
  - 过期 review / 过期 pay 均返回 200（没有 version_conflict）；
  - version 流程失败在 DB 无 version 列（`None == 1`）；
  - 同 version 并发审核两个都返回 200，且最终 review_note/状态被后者覆盖。
- 查询上界（2 个失败）：
  - `/api/claims/?page=1&page_size=5`：`page_size expected 5, got 20`，返回 21 条（全部），SQL 46 条（页面按行查询 clinic/batch 的 N+1）；
  - `/api/batches/`：SQL 13 条（limit 6），对每个批次单独查询 used。
- 浏览器交互（2 个失败）：
  - 两个视口下，过期的旧页面提交 approve 都收到 POST `/review/<id>/` 的 **302** 而不是 409；浏览器登录、定位表单/文本域、填写 note、独立 reviewer API 驳回流程均已真实执行成功，失败发生在对 409 的断言。

## 5. 发现/解释的契约歧义与处理

1. **版本过期与状态非法的错误码优先级**：`POST review` 的 `version` 过期时状态往往也已不是 `submitted`；TASK 同时写了“版本过期 → version_conflict”与“状态非法 → invalid_transition”。本 verifier 对“重复/过期版本 review”统一断言 `version_conflict`（依据 TASK 中“版本过期返回 409 version_conflict”及任务书 F 项明确要求）；实现应先校验版本（或原子条件更新失败即判版本冲突），再判状态。
2. **“每单每种至多一条”是否强制 DB 唯一约束**：TASK 业务约定要求每单每 kind 至多一条，但数据模型段只写“任何新增的唯一约束、索引……”。本 verifier 在迁移测试中直接尝试重复 INSERT，要求数据库拒绝（UniqueViolation/IntegrityError）。若某个正确实现只在服务层用锁保证、没有 DB 唯一约束，该断言会偏严，需要维护者按验收口径决定是否放宽为“迁移后数据至多一条 + API 并发幂等”行为检查。
3. **一次 review 同时改状态与意见时的 version 增量**：TASK 写“每次有效状态变更或审核意见变更都必须使 version 加 1”。本 verifier 按“每次成功操作只 +1”验证（submit +1、review +1、pay +1、cancel +1），而不是同时改状态与意见就 +2；这符合常见乐观锁语义，但原文可被读成 +2，需实现者注意。
4. **未登录 POST 与 CSRF 的先后**：本 verifier 的未登录 POST 请求先取得合法 CSRF cookie/header，再断言 401，避免把 Django CSRF 的 403 误判成“未登录不是 401”；不要求 API 为绕过 CSRF 而 `csrf_exempt`。
5. **draft 取消是否算有效状态变更**：TASK 状态机允许 `draft → cancelled`，属有效状态变更；本 verifier 断言 version +1、重复取消不增。若实现把“草稿取消”视为不增加 version 的特殊情形，会与本测试不一致。
6. **旧浮点舍入样例在 Python 3.11 上的偶然正确**：本地 `round(6.665*3, 2)` 恰为 20.0（12.35×3、0.01×1 也正确），因此这 3 个参数在 starter 上通过；1.005、2.675 真实失败。迁移测试故意写入 6.665×3 字段金额 19.99，以验证“按正确分值重算”确实发生。
7. **确定性并发用例不强制 B 必须阻塞**：行锁用例只保证 A 在锁内被观测阻塞、B 在 A 释放前发出；正确实现若先锁核销单 A 再取批次锁，B 可能先成功、A 在释放后因额度不足 409，最终同样满足一 200 一 409 与数据不变量。测试不绑定某一种锁顺序。
8. **README 缺失**：TASK 多处提及 README，但仓库根目录没有该文件；环境默认值以 TASK、本消息及构建/运行清单为准。

## 6. 复核过程中对测试的修订

- 初版 `test_invalid_review_decision_returns_409_invalid_transition` 直接要求 DB 存在 version 列，导致 starter 在本来已正确的非法 decision 行为上失败。改为“若 DB 有 version 列则断言未变化”，使该用例在 starter 通过、在目标上仍检查版本不变。
- `test_cancel_occupied_claim_writes_release_once...` 原先在第二次取消前先断言 DB version 列存在，starter 会先因缺列失败；调整为先断言第二次取消 200、version 不变、台账仍为 2 条且 sum=0，再检查 DB version，确保 starter 基线暴露“重复 release”这一直接缺陷。
- 初版版本递增用例未单独覆盖“驳回释放一次并 +1”；增加 `test_reject_releases_once_and_increments_version`。
- 本地 UI 自测需要 Chromium revision 兜底，因此 `test_review_ui.py` 增加可选环境变量 `PLAYWRIGHT_CHROMIUM_EXECUTABLE`（容器不设置，默认走 Playwright 自带浏览器）。
- 修正批次汇总用例诊断信息中使用的“创建时状态”快照，改为最终 DB 状态，避免失败消息误导。

## 7. 未覆盖边界与原因

- **容器正式环境未跑**：本地用 Python 3.11.9 + Django 开发服务器 + 3.11 兼容依赖；Docker 镜像（Python 3.12、gunicorn 2 workers×4 threads、镜像内 Playwright 匹配 Chromium）未构建/未运行。正式容器结果需在实现者完成后的交付阶段用 `scripts/run_verifier.sh` 跑；交付阶段结果见第 9 节补记。
- **审核成功表单的浏览器 303 冒烟**（任务书标注可选）：未做浏览器内成功提交；API 成功审核与页面 GET 列表已由旧功能/契约测试覆盖。
- **诊所端页面表单交互**（登录页之外的 clinic UI）：未做 Playwright；诊所建单/提交/取消的 HTTP API 与导出已覆盖。
- **并发取消同一占用单**：未加多线程取消压力测试；已有顺序幂等（重复取消）、迁移唯一约束、并发审核与并发额度测试。若实现仅用“查状态再写”而无线程安全取消，顺序用例可能通过、并发重复 release 可能漏检，属已知剩余风险。
- **字段长度/分页参数边界**：未逐一测试 `note` 2000/500 字符上限、`page`/`page_size` 非数字/超 50/0 的回退、批次不存在/停用的全部组合（已覆盖停用、缺失、类型错误等主要创建校验；分页只覆盖合法 `page=1&page_size=5`）。
- **超额后的 remaining=max(...,0)**：正常情况下 used 不会超过 quota；未构造 used>quota 的破坏性数据验证剩余额截断。
- **迁移回滚**：未验证反向迁移（任务只要求从用户实际 0001 状态向上升级）；未验证大量数据性能。
- **非契约 HTTP 行为**：未系统测试 PUT/DELETE/PATCH 的 405、无关字段、Content-Type 容错、错误 JSON 的额外 detail 字段等；这些不属于本轮验收重点。
- **审核页在超长历史库中的分页**：TASK 未给 /review/ 定义分页；旧功能测试按“页面列出全部 submitted/approved”检查。容器全新 seed 下正常；若实现自行给审核页分页且将新单放到后续页，可能与本测试的“必须出现”假设不符（属于未在 TASK 定义的扩展）。

## 8. 清理与可复现性

- 迁移测试的临时库已检查无残留（`mendpaw_verify_mig_%` 查询为空）。
- 运行期间未改动共享测试库 seed（测试批次在 fixture teardown 中尝试删除；最终库内保留 14 条种子核销单，说明测试行已清理）。
- 已删除本地验证产生的 `repo/starter/**/__pycache__`；verifier 未生成 `.pytest_cache`（始终使用 `-p no:cacheprovider`）。
- 工程师本地自测的原始输出保存在交付复核材料中（不在公开仓库内）；正式 Docker 结果另见 `docs/evidence/`。

## 9. 交付阶段补记（由交付执行者追加，不改变前八节独立设计记录）

- 本文件第 1–8 节是 verifier 工程师在独立上下文中完成的设计、starter 自测与修订记录。其本地自测使用 Python 3.11 与 Django 开发服务器，当时尚未构建或运行 Docker 镜像；这一边界保留如上。
- 交付阶段由实现者/交付执行者在最终仓库状态上完成正式 Docker 验证：`python:3.12-slim-bookworm` 镜像构建、`postgres:16-alpine` 数据库、gunicorn 入口、真实 HTTP/CSRF、独立临时迁移库与 Playwright/Chromium 均在容器内实际运行。
- 最终 gunicorn 入口为同步 worker（`--workers 4 --keep-alive 30 --backlog 2048 --timeout 120`）。早期 gthread 配置下，参考解曾出现 44 passed / 1 failed：6 线程压力用例遇到一次连接重置（`ConnectionResetError(104)`）；改用同步 worker 并延长 keep-alive/backlog 后，参考解连续三次全量通过（最新 70.48s，另两次 55.42s、38.59s）。
- 最终 Docker 实测矩阵：starter 基线 25 failed / 20 passed / 退出 1；参考解 45 passed / 退出 0；`alternatives/alt_serializable` 45 passed / 退出 0；六个残缺变体分别为 3、2、6、1、6、3 个失败，均退出 1。逐条日志、命令与采集时间见仓库根 [README.md](../../README.md) 与 [docs/evidence/](../evidence/)。
- README 已在交付阶段补齐；工程师记录中提到的“仓库根目录不存在 README.md”反映的是设计输入检查时刻，不是最终交付状态。

