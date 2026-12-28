# alt_serializable — MendPaw 核销台替代实现说明

## 交付与结论

- 补丁：[solution.patch](solution.patch)。从干净的 `starter/` 根目录执行 `git apply -p1 solution.patch` 即可应用。
- 替代并发方案：**PostgreSQL `SERIALIZABLE` 隔离 + 有限整体重试**。没有使用 `select_for_update`，没有新增/维护 `Batch.used_cents`，因此 `seed_demo` 不需要修改。
- 只修改 `claims/` 应用代码；保留原 `0001_initial.py` 不变，新增 `0002_decimal_money_version.py`。
- 实现从 `starter/` 源码独立完成，未读取 `reference/`、`verifier/`、`docs/review/` 或任何测试内容，未运行验收测试套件，未访问云端/ClawHunt API。

## 并发控制：SERIALIZABLE + 整体重试

核心在 `claims/services.py` 的 `_run_serializable(operation)`：

1. 每次尝试进入一个新的 `transaction.atomic()`；如果是顶层事务，第一条 SQL 是
   `SET TRANSACTION ISOLATION LEVEL SERIALIZABLE`。
2. `operation` 内部**每次都重新读取** claim/batch 并重新执行权限、状态、版本、额度和唯一性校验；不沿用失败尝试中读到的对象或余额。
3. 只在以下数据库错误上整体重试：`40001`（serialization_failure）、`40P01`（deadlock_detected）、以及约束名为 `claims_ledger_claim_kind_uniq` 的 `23505` 唯一键竞争。
4. 最多 10 次尝试；失败后事务整段回滚，再随机短暂退避（约 2ms–80ms），不在事务内 sleep，也不使用进程内锁。
5. 10 次耗尽时抛出受控的 `concurrency_conflict` / HTTP 503，数据不变；本地压测没有触发该分支。
6. 嵌套在已有 atomic 中（例如 Django `TestCase` 的外层事务）无法更改隔离级别或整段重试，此时沿用外层事务，不执行 `SET TRANSACTION`。真实 HTTP 请求、runserver 并发测试均为顶层事务，走真正的 SERIALIZABLE 路径。

### 与“批次行锁参考解”的不同点

- 不锁定 `Batch` 或 `Claim` 行；额度检查读和后续状态/台账写处于同一个可串行化事务中。
- 并发提交时，两个事务对“批次内 active claims 的聚合读”和“插入/更新 claims、ledger”形成 rw-antidependency，PostgreSQL SSI 会中止其中一个并返回 40001；重试重新读取已提交的占用额，再返回 `quota_exceeded` 或成功。
- 并发取消、驳回、审核和支付也复用同一事务包装与重试；取消重复请求靠“状态已是 cancelled 直接返回”以及 `(claim, kind)` 唯一约束保证幂等，不需要逐行锁。
- 版本检查仍在事务内先校验再写入：版本缺失/非整数/过期都返回 `version_conflict` 409 和 `current`；版本正确但状态或 decision 非法返回 `invalid_transition` 409 和 `current`。成功状态变更/审核意见变更 `version += 1`，重复取消不加版本。
- `API` 与审核页面都调用 `services.py` 的同一组 `submit_claim / cancel_claim / review_claim / pay_claim`，页面不是旁路。

## 金额与数据迁移

- `claims/money.py` 全部改为 `Decimal`：
  - `compute_amount = (unit_price * quantity).quantize(Decimal("0.01"), ROUND_HALF_UP)`
  - `cents` 用 `Decimal * 100` 后按 `ROUND_HALF_UP` 取整，负数按远离零方向舍入。
  - `format_price` 固定三位小数。
  - `parse_unit_price` 仍校验 `0.001–1000.000`、有限小数、最多三位小数。
- `claims/models.py`：三处金额字段改为 `DecimalField`；新增 `Claim.version = PositiveIntegerField(default=1)`；新增 `LedgerEntry` 的 `(claim, kind)` 唯一约束 `claims_ledger_claim_kind_uniq`。
- 新迁移 `0002_decimal_money_version.py` 的操作顺序：
  1. AlterField：`Claim.unit_price` → `numeric(10,3)`；`Claim.amount`、`LedgerEntry.amount` → `numeric(12,2)`；
  2. AddField：`Claim.version`，默认 1（旧行自动为 1）；
  3. RunPython `deduplicate_ledger`：在唯一约束前，按 `(claim, kind)` 保留最旧的行，删掉旧代码重复取消可能留下的多余 release；
  4. AddConstraint：`(claim, kind)` 唯一；
  5. RunPython `recompute_legacy_money`：按迁移后的 `unit_price`（Decimal）乘 `quantity`，`ROUND_HALF_UP` 重算 `Claim.amount`，把已有 `reserve` 台账金额改为负数、`release` 改为正数，并把 `version` 置 1。

迁移顺序说明：本地第一次在旧库上升级时，先更新父表 `Claim` 再在同一迁移中 `ALTER TABLE claims_ledgerentry ADD CONSTRAINT`，PostgreSQL 因延迟外键触发器存在 pending trigger events 拒绝；已改成“先仅删子表重复行 → 加约束 → 最后更新父表/台账”，从 0001 重建旧库后升级通过。未修改 0001。由于采用 SERIALIZABLE 方案，没有 `Batch.used_cents` 回填，seed_demo 的声明式创建流程保持原样。

## API / 页面 / 权限

- `claims/api.py`：
  - `GET /api/claims/` 分页，返回 `count/page/page_size/results`；reviewer 全部、clinic 本机构；`select_related("clinic", "batch")` 消除 N+1，按 id 升序。
  - `page` 默认 1，非法回退 1；`page_size` 仅接受 1–50，缺失/非整数/小于 1/超过 50 均按非法值回退 20（按题面“非法值回退到 20”实现）。
  - `GET /api/batches/` 使用 `Subquery + Sum + Coalesce` 聚合占用额，不逐批查询；单请求 SQL 4 条（含会话/权限）。
  - `/api/me/` 使用 `get_token` 并 `ensure_csrf_cookie`；所有 API 未登录返回 401 JSON，诊所审核/支付/台账 403，审核员创建/提交 403，跨诊所读取/提交/取消 404。
  - 审核、支付、取消、提交的成功与错误结构均复用 services 的 `ClaimFailure`；`quota_exceeded` 为 409，`version_conflict/invalid_transition` 带 `current`。
- 审核页面：
  - 正常页面表单（共享片段 `_review_form.html`）带隐藏 `version`、`textarea id="review-note-<id>" name="note"`、两个 `name="decision"` 的按钮。成功 POST 返回 **303** 到 `/review/`。
  - 失败返回 409 的独立 HTML 模板 `claims/review_conflict.html`：
    - 专用 `.conflict-panel`，不复用常规 `.notice`/`.error` 横幅；
    - 同一元素带 `data-conflict-notice` 与 `role="alert"`，文本同时含“审核冲突”“已被其他人更新”；
    - 最新状态元素带 `data-claim-status="<claim id>"`，文本为最新英文状态枚举；
    - 提交的 `note` 原样（经 HTML 转义）回填，保留前导换行/空格；隐藏版本换成最新版本；
    - `autofocus` + DOMContentLoaded 脚本 `focus()` 把键盘焦点放回 textarea（光标到末尾）；
    - 没有任何自动提交/自动重放逻辑。
  - 状态非法但版本正确也走同一个 409 冲突页。页面 POST 仍要求 reviewer，诊所用户 403。
- CSV 按角色范围导出；ledger 仅 reviewer 可读，支持 batch 过滤；审核员可取消任意机构、诊所仅本机构。
- 旧入口保留：登录、首页跳转、诊所建单/提交/取消页面、审核、CSV 均可继续使用。

## 改动文件

- `claims/money.py` — Decimal 金额计算。
- `claims/models.py` — Decimal 字段、version、唯一约束。
- `claims/migrations/0002_decimal_money_version.py` — 新增迁移（0001 未动）。
- `claims/services.py` — SERIALIZABLE 重试、统一权限/状态/版本/台账规则。
- `claims/api.py` — 权限、分页、批次聚合、CSRF/错误响应。
- `claims/views.py` — 页面统一调用 services、303、409 冲突页、CSV 范围。
- `claims/templates/claims/_review_form.html` — 共享审核表单片段。
- `claims/templates/claims/review_home.html` — 使用共享表单片段。
- `claims/templates/claims/review_conflict.html` — 独立冲突页面。
- `claims/static/claims/style.css` — 冲突面板与移动端样式。

未新增框架、服务或外部依赖；未改 `starter/0001_initial.py`、`Docker`、`README`、`PROVENANCE`、`verifier/`、`reference/` 或 `variants/`。

## 本地实测

本地环境：venv Python **3.11.9**（任务目标写 3.12，本机 venv 为 3.11.9）、Django 5.1.15、psycopg 3.3.11、requests 2.32.3、Playwright 1.49.1、Microsoft Edge 158.0.4370.61；PostgreSQL 容器 `mendpaw-dev-db`，端口 35436，用户 `mendpaw`，信任认证。测试脚本在工作根 `alt-checks/`，测试数据库在本地 PostgreSQL 容器中，均不在交付 repo 中。

### 1) 干净新库迁移与种子

在 `alt-build/` 下设置 `DB_NAME=mendpaw_alt` 等环境变量后执行：

```text
python -B manage.py migrate --noinput
python -B manage.py seed_demo
```

结果：迁移全部 OK，输出 `Seeded synthetic MendPaw demo data.`，退出码 0。

### 2) 金额样例与列类型

脚本 `alt-checks/money_schema_check.py`（仅本地测试，不随交付）使用真实 ORM/PostgreSQL：

```text
1.005×1 -> 1.01 (101 cents)
2.675×1 -> 2.68 (268 cents)
6.665×3 -> 20.00 (2000 cents)
12.350×3 -> 37.05 (3705 cents)
0.01×1 -> 0.01 (1 cent)
```

同时断言 `cents(-1.01)=-101`、非法单价/超过三位小数被拒绝，以及数据库列类型为 `numeric(10,3)` / `numeric(12,2)` / `integer`、唯一约束存在。退出码 0。

### 3) 从 0001 旧浮点库升级

对独立库 `mendpaw_alt_mig`：

```text
python -B manage.py migrate claims 0001 --noinput
python -B alt-checks/migration_insert.py    # raw SQL 插入旧 float8 claims/ledger
python -B manage.py migrate --noinput
python -B alt-checks/migration_verify.py
```

插入的旧数据包含 1.005、2.675、6.665×3、12.35×3、0.010、1000.000×10，并故意包含旧重复 release。迁移后验证结果：`1.005→1.01`、`2.675→2.68`、`6.665×3→20.00`、`12.35×3→37.05`、`1000.000×10→10000.00`，`reserve` 全为负、`release` 全为正，重复 release 去重为一条，所有旧 claim 的 `version=1`；类型和唯一约束正确。迁移命令和验证脚本退出码均为 0。

### 4) API / 权限 / 状态机 / 审核页 HTML / SQL 上界

在 `mendpaw_alt` 上执行 `python -B alt-checks/smoke_api.py`，退出码 0。断言覆盖：

- 种子金额与批次汇总、`amount_cents` 与 DB/ledger 一致；
- 诊所/审核员范围、跨机构 404、诊所审核/支付/台账 403、审核员创建/提交 403、未登录 401 JSON；
- 字段校验（金额范围、三位小数、数量 1–10、批次启用、字符长度等）；
- 提交恰好用尽/超一分拒绝、失败不改 version 且不留 ledger；
- 取消 draft/submitted/approved，paid/rejected 返回 invalid_transition，重复取消幂等不加版本、不重复 release；
- 审核 approve/reject、pay、版本冲突、非法迁移、审核意见长度，失败不改数据；
- ledger 按 batch 过滤、金额为整数分、各批 ledger 求和等于 `-used_cents`；
- CSV 表头、排序、角色范围、`text/csv` 与 `claims.csv` 附件名；
- 审核页 GET 表单隐藏 version/textarea/按钮、POST 成功 303、过期版本 409 HTML 的 `data-conflict-notice role=alert`、中文提示、最新状态、note 原文、最新隐藏版本、autofocus/焦点脚本、无自动 replay、DB/ledger 不变；当前版本但非法状态同样 409 冲突页；
- 旧页面创建/提交/取消与跨诊所 404。

SQL 次数（Django `CaptureQueriesContext`，含 session/auth）实测：

```text
GET /api/claims/?page_size=5   reviewer: 5 条（上限 10）
GET /api/claims/?page_size=5   clinic:   5 条（上限 10）
GET /api/batches/              reviewer: 4 条（上限 6，含权限）
GET /api/batches/              clinic:   4 条（上限 6）
```

### 5) 真实 HTTP 多线程并发

另建 `mendpaw_alt_conc`，在本机 HTTP 端口 18082 启动 `runserver --noreload`。为放大竞争窗口，在该**测试库**安装仅用于测试的 `BEFORE INSERT ON claims_ledgerentry` 触发器（`pg_sleep(0.20)`），未进入交付代码。执行 `python -B alt-checks/conc_http.py`，退出码 0：

- 真实表单登录+CSRF：缺少 `X-CSRFToken` 的 POST 返回 403，带 token 返回正常；
- 3 轮、每轮 10 个并发提交（每单 600 分、批次额度 1000 分）：每轮恰好 **1 个 200 + 9 个 409 `quota_exceeded`**；只有 1 条 reserve，used=600；9 个失败单保持 draft/version=1；
- 8 个并发提交（每单 500 分、额度 1000 分）：恰好 **2 个 200 + 6 个 409**，used=1000，2 条 reserve；
- 8 个并发取消同一 submitted 单：全部 200，均为 cancelled/version=3，恰好 1 reserve + 1 release；
- 8 个并发审核同一 submitted 单（同一 version=2，approve/reject 混合）：恰好 1 个 200，其余 7 个 409 `version_conflict`，每个冲突响应都带最新 current（winner 状态、version=3）；终态、review_note、ledger 与 winner 一致；
- 3 轮 cancel vs reject 混合竞争：每次 200/409 各一，终态 cancelled 或 rejected、version=3，恰好一条 release；
- 所有竞态后 `/api/batches/` 的 used/remaining 与 DB 计算一致，ledger 求和仍等于 `-used`。

### 6) 真实浏览器：焦点、409 内容和双视口

另建 `mendpaw_alt_ui` 并启动服务；用 Playwright 1.49.1 驱动本机 Microsoft Edge headless，执行 `python -B alt-checks/ui_browser.py`，退出码 0：

- 1280×800 与 390×844 两种视口下，浏览器真实登录后打开 `/review/`、填写含换行/尖括号/中文的 note，另一审核员用 API 先更新版本，再点击 Reject；
- POST 返回 409 HTML；`[data-conflict-notice]` 数量 1、`role="alert"`，含“审核冲突”“已被其他人更新”，不复用 `.notice`/`.error` 横幅；
- `[data-claim-status="<id>"]` 文本为最新 `approved`；隐藏 version 为最新 3；
- textarea 的 `input_value()` 与提交前完全一致（含前导空行和脚本样文本），未执行注入脚本；
- `document.activeElement.id == "review-note-<id>"`，光标在文本末尾；等待 900ms 后焦点仍在、没有第二次 POST（无自动重放）；DB 仍为 approved/version=3、review_note 为 API 写入值，无新增 ledger；
- 两视口下冲突通知与 textarea 的 bounding box 都在视口内（桌面：notice y≈131、textarea y≈326；移动：notice y≈180、textarea y≈442，均在 844 高度内），CSS 冲突面板 6px 左边框已加载。

### 7) 静态与补丁校验

```text
python -B manage.py check                         # exit 0, no issues
python -B manage.py makemigrations --check --dry-run  # exit 0, No changes detected
git apply --check -p1 solution.patch              # 在干净 starter 副本上 exit 0
git apply -p1 solution.patch                      # exit 0
python -B manage.py check                         # 应用后 exit 0
```

补丁应用后的文件与构建目录内容一致（本地因 Git `core.autocrlf` 出现 CRLF/LF 行尾差异，按规范化行尾比较一致；文件内容和行为相同）。

## 未验证部分 / 注意事项

- 没有读取或运行 `verifier/`，也没有运行完整的 Docker/README 验收流程；上述均为本替代实现的独立黑盒/真实服务自测。
- 本机 venv 是 Python **3.11.9**，未在 Python 3.12 上实跑；代码未使用 3.11 专属特性。
- 浏览器验证使用本机安装的 Microsoft Edge 158 + Playwright 1.49.1，不是 Playwright 自带 Chromium；未做视觉截图对比，只断言了 DOM、焦点、样式计算和视口内 bounding box。
- 并发测试用测试库触发器制造延迟，属于黑盒竞争放大，不改变交付代码；没有观察到 10 次重试耗尽的 503。
- `page_size` 按题面“非法值回退到 20”实现为：有效范围 1–50，其余（含 0、负数、非整数、>50）回退 20；当题目意图是对 >50 截断为 50 时，此处的精确回退值口径需要确认。
