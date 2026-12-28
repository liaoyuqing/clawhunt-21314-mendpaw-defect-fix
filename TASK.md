# MendPaw 绝育补助核销台：Django + PostgreSQL 缺陷修复任务

MendPaw 是一个原创虚构的社区动物福利补助核销台：合作诊所替居民提交犬猫绝育补助申请，基金会按批次额度审核、支付并在台账记账。机构、诊所、姓名、动物、交易与全部种子数据均为合成数据，不来自任何真实诊所或生产系统。

你接手的是旧工程 `starter/`。旧功能已经可以登录、建草稿、提交、审核、取消、支付和导出 CSV；但过去一周出现了三类真实投诉。请在**保留旧功能**的前提下，基于原始任务与现有数据库迁移历史修复下列缺陷。不要新增与本题无关的框架、服务或外部依赖；不要修改 `verifier/`、`reference/` 或 `variants/` 来让测试通过；不要改动已有的 `0001_initial` 迁移文件，只能新增迁移。

## 运行环境与入口

- Python 3.12、Django 5.1.15、psycopg 3、PostgreSQL 16；依赖锁定在 `requirements.lock`。
- `docker compose up -d --build db web` 启动数据库和 Web 入口；Web 启动时执行迁移、种子与静态文件收集，监听 8000 端口。详见 `README.md`。
- 所有接口都走真实 HTTP 会话登录（Django session + CSRF），数据库为真实 PostgreSQL；不要以 SQLite 或内存假数据替代。
- 种子演示账号（仅本地教学演示）：`dana` 属于 `willow-creek` 诊所；`rowan` 属于 `juniper-lane` 诊所；`mara` 属于 `mendpaw` 基金会审核员。三者的演示登录码均为 `mendpaw-demo`，登录页为 `/accounts/login/`。

## 业务状态与记账约定

核销单状态：`draft` → `submitted` → `approved` 或 `rejected`；`approved` → `paid`；`draft`、`submitted`、`approved` 可转为 `cancelled`，`paid` 不可取消。任何其他迁移必须拒绝且不修改记录。`rejected` 不进入 `paid`。

占用额度的是 `submitted`、`approved`、`paid` 三种状态的金额之和；`draft` 不占额度，`rejected`、`cancelled` 不占额度。额度按分计算，必须允许恰好用尽，超出一分钱即拒绝。

台账是只追加的 `LedgerEntry`：提交时写一条 `kind=reserve`、金额为负的占用；驳回或取消占用中的核销单时写一条 `kind=release`、金额为正的释放；草稿取消不写台账。同一核销单的 `reserve` 与 `release` 各自的金额必须等于该单最终金额（释放为正、占用为负），每单每种至多一条；重复取消不得重复冲正。台账按批次求和（转成“分”后）应等于该批次占用金额的相反数。

## 三轮委托反馈与验收契约

### 第一轮：金额只算到分，旧浮点数据要迁移

- 旧工程的 `unit_price`、`amount` 与台账金额使用浮点字段和浮点运算，并在最终金额上使用 Python 的银行家舍入，导致 `1.005`、`2.675` 等样例少一分钱或一分钱漂移，台账随之不平。
- 目标：单价列改为 `numeric(10,3)`（Django `DecimalField(max_digits=10, decimal_places=3)`，允许三位小数），核销单金额列与台账金额列改为 `numeric(12,2)`（Django `DecimalField(max_digits=12, decimal_places=2)`）。全程用十进制计算，只在计算“最终金额”时按 `ROUND_HALF_UP` 量化到分。单价样例：`1.005×1 → 1.01`、`2.675×1 → 2.68`、`6.665×3 → 20.00`、`12.35×3 → 37.05`、`0.01×1 → 0.01`。API 的 `amount_cents` 必须与上述分值一致。
- 旧数据库里已经存在的浮点核销单与台账必须由**新增的数据迁移**回填为正确分值（不能删库重建，不得改写 `0001_initial`）。迁移后旧单金额与台账的 reserve/release 金额都按正确分值重算；所有已有核销单的 `version` 从 1 开始。
- 同一核销单的台账金额只能是整数分，并且 API 响应、数据库行与批次汇总一致。

### 第二轮：并发提交把批次额度核超了

- 旧工程在提交时先在 Python 里读已占用额度，再保存，既不锁批次也不把检查与写入放进同一个并发控制单元。多个请求抢同一批次的最后一个名额时，都能读到旧余额并成功，导致承诺金额超过批次 `quota_cents`。
- 目标：提交必须原子化，任意并发下批次内 `submitted/approved/paid` 的金额之和不得超过 `quota_cents`；恰好用尽要成功；超出返回 HTTP 409、JSON 中 `error` 为 `quota_exceeded`，且不得留下半条核销状态或台账记录。失败请求不得改变核销单的 `version`。
- 驳回、取消、提交与审核之间的额度竞争也必须保持同一不变量。允许使用行锁、原子条件计数、可串行化隔离加有限重试等任一正确实现；不得用进程内锁或仅靠 asleep 降低概率。

### 第三轮：越权、过期审核页覆盖与页面反馈

- 旧工程接口不按登录诊所过滤核销单，诊所可以通过顺序 id 读取或操作别家诊所的核销单；审核接口忽略版本，旧页面可以把已经驳回或已支付的状态整行覆盖；审核页也不告诉审核员冲突。
- 目标：
  - 诊所账号只能看到、提交、取消自己机构（`Profile.organization`）的核销单；对别家诊所的核销单进行读取、提交、取消时，统一返回 HTTP 404（不要泄露是否存在）。诊所账号不能调用审核、支付、台账接口，返回 HTTP 403；未登录 API 调用返回 HTTP 401 JSON。
  - 审核员（`role=reviewer`）可读取全部核销单，但不能替诊所创建或提交；可审核、支付、取消、查看台账。
  - 核销单增加整数 `version`（默认 1）。每次有效状态变更或审核意见变更都必须使 `version` 加 1；幂等重复取消不加版本。`POST /api/claims/<id>/review/` 与 `POST /api/claims/<id>/pay/` 必须带当前 `version`，使用条件更新或等价的原子校验：版本过期返回 HTTP 409、`error=version_conflict`，并返回最新 `current` 核销单；状态非法返回 HTTP 409、`error=invalid_transition`，并返回 `current`。冲突或非法迁移不得改变任何字段或台账。
  - 审核页 `GET /review/` 列出 `submitted` 与 `approved` 的核销单；每张单的审核表单有 `note` 文本域（`id="review-note-<claim id>"`、`name="note"`）、隐藏字段 `version`，以及两个提交按钮 `name="decision"` 值分别为 `approved`、`rejected`。表单提交到 `POST /review/<id>/`，成功时返回 303 跳到 `/review/` 并更新状态。
  - 若表单携带的 `version` 过期，`POST /review/<id>/` 必须返回 HTTP 409 的 HTML 页面（不是重定向，不是 200）：页面包含可见的 `[data-conflict-notice]` 元素且其 `role="alert"`，文字同时包含“审核冲突”和“已被其他人更新”；显示该单最新状态（元素带 `data-claim-status="<claim id>"`，文本为最新状态英文枚举值）；保留用户刚提交的 `note` 原文在文本域中；页面加载后键盘焦点回到该文本域（`document.activeElement.id == "review-note-<claim id>"`）；不得自动重放提交，最新状态与版本保持不变。页面在 1280×800 和 390×844 视口下均可操作，冲突通知与文本域可见。
- 审核员 API 与页面使用同一套状态、版本和台账规则；页面表单不得成为绕过权限或版本检查的旁路。

## HTTP 契约

除登录与页面外，API 均返回 JSON。成功时返回 JSON 对象；错误 JSON 形如 `{"error": "版本冲突码", ...}`。字段与端点：

- `GET /api/me/`：需登录。返回 `{"username","role","organization","csrf_token"}`，并确保发出 CSRF cookie。`role` 为 `clinic` 或 `reviewer`，`organization` 为机构 slug。
- `GET /api/claims/`：需登录。支持查询参数 `page`（默认 1）与 `page_size`（默认 20，最大 50，非法值回退到 20）。返回 `{"count": 总数, "page": 当前页, "page_size": 实际页大小, "results": [Claim JSON...]}`。诊所只返回本机构；审核员返回全部，按 id 升序。`page_size=5` 时 `results` 长度不超过 5 且与 `count` 一致。查询次数必须与页大小无关，单次请求不超过 10 条 SQL（不含测试自身的登录会话构造）；必须避免按行访问诊所与批次信息的 N+1。
- `GET /api/claims/<id>/`：需登录。诊所只能读本机构；跨机构返回 404。审核员可读全部。空/不存在返回 404。
- `GET /api/batches/`：需登录。返回 `{"results": [{"id","code","name","quota_cents","used_cents","remaining_cents","is_active"}, ...]}`，按 id 升序；`used_cents` 为上述占用状态金额之和（按分），`remaining_cents = max(quota_cents - used_cents, 0)`。查询次数不超过 6 条 SQL。
- `POST /api/claims/`：诊所账号。JSON 体：`batch_id`（整数，必须是存在且启用的批次）、`animal_name`（1–80 字符）、`note`（可选，最多 2000 字符）、`quantity`（整数 1–10）、`unit_price`（0.001–1000.000，最多三位小数，字符串或数字均可）。创建 `draft`，`clinic` 取登录诊所，金额按规则计算，`version=1`；返回 HTTP 201 与 Claim JSON。字段非法返回 HTTP 400、`error=invalid_request`。
- `POST /api/claims/<id>/submit/`：仅该单所属诊所。成功返回 200 与 Claim JSON；额度不足返回 409 `quota_exceeded`；状态不是 `draft` 返回 409 `invalid_transition` 与 `current`。跨诊所或不存在返回 404。
- `POST /api/claims/<id>/cancel/`：所属诊所或审核员。`draft`、`submitted`、`approved` 成功转为 `cancelled`，占用中的单只写一条释放台账并加版本；`cancelled` 重复取消返回 200 与同一核销单，不新增台账、不增加版本；`paid` 返回 409 `invalid_transition` 与 `current`；诊所跨机构返回 404，审核员可取消任意机构。
- `POST /api/claims/<id>/review/`：仅审核员（否则 403；未登录 401）。JSON 体：`decision` 为 `approved` 或 `rejected`，`version` 为整数，`note` 可选、最多 500 字符。只有 `submitted` 可审核；`rejected` 写释放台账并保存意见；`approved` 保存意见但不释放额度。成功返回 200 与 Claim JSON。版本过期 409 `version_conflict`，状态或 decision 非法 409 `invalid_transition`；两者都带最新 `current`，且不改数据。
- `POST /api/claims/<id>/pay/`：仅审核员。JSON 体 `version` 整数，只有 `approved` 可转为 `paid`；成功返回 200 与 Claim JSON；版本过期 409 `version_conflict`，状态非法 409 `invalid_transition`，均带 `current`，不改数据。
- `GET /api/ledger/?batch_id=<id>`：仅审核员（诊所 403）。返回 `{"results":[{"id","claim_id","batch_id","kind","amount_cents","created_at"}, ...]}`，按 id 升序，可按批次过滤；`amount_cents` 为整数分（reserve 为负，release 为正）。
- Clinic JSON 的字段至少为：`id, clinic, batch_id, batch_code, animal_name, note, quantity, unit_price, amount_cents, status, version, review_note, created_at, updated_at`。`clinic` 为机构 slug；`unit_price` 为三位小数字符串；时间是 ISO 8601 字符串。
- `GET /export/claims.csv`：需登录。审核员导出全部、诊所只导出本机构。CSV 表头固定为 `id,clinic_slug,batch_code,animal_name,quantity,unit_price,amount_cents,status`；按 id 升序；成功返回 HTTP 200、`Content-Type: text/csv` 与附件名 `claims.csv`。

## 数据模型与迁移契约

- 既有表名保持 Django 默认：`claims_organization`、`claims_batch`、`claims_claim`、`claims_ledgerentry`。既有字段保持原名与语义：`Organization(name, slug, kind)`、`Batch(code, name, quota_cents, is_active)`、`Claim(clinic, batch, animal_name, note, quantity, unit_price, amount, status, review_note, created_at, updated_at)`、`LedgerEntry(claim, batch, kind, amount, created_at)`。可以按需新增带默认值的列或表，但不得破坏这些既有列的读取、写入与迁移。
- 目标迁移后的 PostgreSQL 列类型：`claims_claim.unit_price` 为 `numeric(10,3)`，`claims_claim.amount` 与 `claims_ledgerentry.amount` 为 `numeric(12,2)`；`claims_claim.version` 为整数且旧行为 1。参考或替代实现可以使用不同迁移名，但必须从用户实际拿到的 `0001_initial` 状态升级，并保留该迁移文件。
- 任何新增的唯一约束、索引或辅助字段都不得依赖只在进程内有效的状态；并发正确性须成立在“两个独立数据库连接、两个独立 Web 线程”的前提下。

## verifier 的运行方式与公平性

- `verifier/` 是黑盒验收测试，由未参与实现且未阅读参考解的独立工程师编写。它通过真实 HTTP 会话、PostgreSQL 外部查询和浏览器页面验证，不导入 `claims.money`、`claims.services` 等私有实现模块；仓库查询次数用例只通过 Django 测试客户端调用公开 HTTP 路由并统计 SQL，不绑定私有函数名。
- 验收测试分为旧功能回归、金额与迁移、并发额度、权限与状态版本、查询上界、浏览器交互。任何满足上述契约的实现都应通过；仅针对特定内部函数名、特定模板结构或参考补丁做特判的“规避式实现”不属于正确实现。
- 初始 `starter/` 应让旧功能回归全部通过，而新契约测试真实失败；`reference/solution.patch` 应用后全部通过；`alternatives/` 中方法不同的正确实现也全部通过；`variants/` 中每一类不完整实现至少被一条契约测试判失败。

## 评分与交付自查

1. 用 `git apply` 在 `starter/` 上应用你的改动（或直接改 `starter/` 并保留补丁可复现）；运行 `README.md` 里的全部命令。
2. 不要伪造测试输出或删除失败用例；不要通过修改 verifier、跳过测试、硬编码 id/响应或写死 seed 来规避。
3. 最终工程须能由干净空数据卷启动，迁移、种子、登录、API、页面与导出均可用。

## 原始验收标准（AC 原文）

1. 一道完整的「Django + Postgres·缺陷修复」题：任务说明、初始 workspace、参考解、verifier 齐全。
2. 环境能独立启动并稳定复现。
3. verifier 由工程师独立设计复核，覆盖功能与回归，含正确性检查，适用时含性能/交互。
4. 不完整实现与规避测试不通过；不同正确实现均通过。
5. 附来源与授权说明。
