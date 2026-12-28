# MendPaw 绝育补助核销台：Django + PostgreSQL 缺陷修复题包

MendPaw 是一个**原创、虚构**的社区动物福利绝育补助核销系统：合作诊所替居民提交补助申请，基金会按批次额度审核、支付，并在只追加台账中记录占用与释放。机构、诊所、姓名、动物、动物诊疗记录、批次与全部种子数据均为合成数据，不来自任何真实机构或生产系统。

本题包是一道完整的工程缺陷修复题：提供任务说明、可运行的初始故障工程、参考补丁、独立设计的黑盒 verifier、一个方法不同的正确替代实现、六类残缺反例，以及真实 Docker 运行日志。

## 目录

| 路径 | 内容 |
| --- | --- |
| [TASK.md](TASK.md) | 原始任务、HTTP 契约、数据模型与迁移契约、AC 原文 |
| [starter/](starter/) | 初始故障工程（Django 5.1 + PostgreSQL 16）；旧功能可用，存在三类缺陷 |
| [reference/solution.patch](reference/solution.patch) | 参考解补丁：Decimal/numeric、行锁原子提交、机构隔离、状态机与乐观锁、冲突页面反馈 |
| [verifier/](verifier/) | 独立黑盒验收测试（45 项）：HTTP、PostgreSQL 外部查询、迁移临时库、Playwright 双视口、SQL 上界 |
| [alternatives/alt_serializable/](alternatives/alt_serializable/) | 方法不同的正确实现：PostgreSQL `SERIALIZABLE` + 有限重试，未使用 `select_for_update` |
| [variants/](variants/) | 相对参考解的六类残缺反例补丁 |
| [docs/review/verifier-independent-review.md](docs/review/verifier-independent-review.md) | verifier 工程师的独立设计记录：输入范围、用例矩阵、契约歧义、修订与未覆盖边界 |
| [docs/evidence/](docs/evidence/) | 真实 Docker 验收日志（基线、参考解、替代实现、六个反例） |
| [scripts/](scripts/) | 容器入口、verifier 启动脚本、隔离式目标运行脚本 |
| [PROVENANCE.md](PROVENANCE.md) / [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) / [LICENSE](LICENSE) | 来源、授权、第三方依赖与许可 |

## 环境与依赖

- 需要 Docker Engine 或 Docker Desktop，带 Compose v2；无需在宿主机安装 Python 或 PostgreSQL。
- 镜像：`python:3.12-slim-bookworm` 与 `postgres:16-alpine`；构建时从公开 PyPI 安装锁定依赖，并由 Playwright 下载 Chromium（见 [Dockerfile](Dockerfile)、[requirements.lock](requirements.lock)）。
- 实测环境：Docker 29.10.1、Docker Compose v5.8.1；容器内 Python 3.12.16、Django 5.1.15、psycopg 3.3.11、gunicorn 23.0.0、whitenoise 6.8.2、pytest 8.3.4、requests 2.32.3、playwright 1.49.1；数据库 PostgreSQL 16。
- Web 入口为 gunicorn 多 worker 同步模式（`--workers 4 --keep-alive 30 --backlog 2048 --timeout 120`，可用环境变量 `WEB_WORKERS` / `WEB_BIND` 覆盖），数据库为真实 PostgreSQL，不使用 SQLite 或内存替代。
- 首次构建需要从公开镜像仓库、PyPI 与 Playwright 下载资源；构建完成后启动与验收不需要外网业务接口。
- 仓库根目录的 `.gitattributes` 统一要求文本文件以 LF 检出，确保在 Windows 上 clone 后的容器脚本、补丁与配置仍可直接用于 Linux 容器。

## 快速启动与演示

```bash
docker compose up -d --build web
```

`web` 启动时会运行 `migrate`、`seed_demo` 与 `collectstatic`，随后监听容器 8000 端口；Compose 默认把它映射到宿主机 39114 端口。用浏览器打开宿主机 39114 端口上的 `/accounts/login/`。演示账号（仅本地合成演示，不是任何线上服务凭据）：

- 诊所用户 `dana`，登录码 `mendpaw-demo`，机构 `willow-creek`；
- 诊所用户 `rowan`，登录码 `mendpaw-demo`，机构 `juniper-lane`；
- 审核员 `mara`，登录码 `mendpaw-demo`，机构 `mendpaw`。

停止并清理数据卷（恢复干净空库）：

```bash
docker compose down -v
```

## 自动验收（Docker，推荐）

两个隔离式脚本都会把 `starter/` 复制到临时目录，按需应用补丁，启动独立 Compose 项目（随机项目名、空数据卷、随机宿主机端口），运行 verifier，最后删除临时目录与数据卷，并返回 pytest 退出码。

### 1. starter 基线

PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_target.ps1
exit $LASTEXITCODE
```

Bash：

```bash
bash scripts/run_target.sh
echo $?
```

预期：旧功能回归 9 项全部通过；新契约测试按题面真实失败；合计 **25 failed, 20 passed**，退出码 **1**。实测日志见 [docs/evidence/baseline-docker.log](docs/evidence/baseline-docker.log)。

### 2. 参考解

PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_target.ps1 -Patch reference/solution.patch
exit $LASTEXITCODE
```

Bash：

```bash
bash scripts/run_target.sh reference/solution.patch
echo $?
```

预期：**45 passed**，退出码 **0**。实测日志见 [docs/evidence/reference-docker.log](docs/evidence/reference-docker.log)。

### 3. 方法不同的正确替代实现

PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_target.ps1 -Patch alternatives/alt_serializable/solution.patch
exit $LASTEXITCODE
```

Bash：

```bash
bash scripts/run_target.sh alternatives/alt_serializable/solution.patch
echo $?
```

该实现使用 `SERIALIZABLE` 隔离与有限整体重试，未使用行锁，也未改写种子数据；预期同样 **45 passed**，退出码 **0**。实测日志见 [docs/evidence/alternative-docker.log](docs/evidence/alternative-docker.log)，设计与实测说明见 [alternatives/alt_serializable/NOTES.md](alternatives/alt_serializable/NOTES.md)。

### 4. 六类残缺反例

每个变体相对参考解只引入一类缺陷，必须先应用 `reference/solution.patch`，再应用对应 `variants/*.patch`。PowerShell：

```powershell
foreach ($v in @('v1_no_row_lock','v2_python_check_no_transaction','v3_float_round','v4_missing_org_filter','v5_unconditional_update','v6_duplicate_reversal')) {
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_target.ps1 -BasePatch reference/solution.patch -Patch "variants/$v.patch"
  Write-Output "$v exit=$LASTEXITCODE"
}
```

Bash（参数顺序：先变体补丁，后基础补丁）：

```bash
for v in v1_no_row_lock v2_python_check_no_transaction v3_float_round v4_missing_org_filter v5_unconditional_update v6_duplicate_reversal; do
  bash scripts/run_target.sh "variants/$v.patch" reference/solution.patch
  echo "$v exit=$?"
done
```

预期六个变体全部以退出码 **1** 结束；实测被捕获的测试如下。

| 变体 | 残缺点 | 实测结果 | 被捕获的测试（节选；全量见日志） | 日志 |
| --- | --- | --- | --- | --- |
| `v1_no_row_lock` | 去掉全部 `select_for_update` | 3 failed, 42 passed | 行锁交错并发、6 线程压力并发、并发审核仅一胜 | [v1_no_row_lock.log](docs/evidence/variants/v1_no_row_lock.log) |
| `v2_python_check_no_transaction` | 提交去掉事务和锁，先读后写 | 2 failed, 43 passed | 行锁交错并发、6 线程压力并发 | [v2_python_check_no_transaction.log](docs/evidence/variants/v2_python_check_no_transaction.log) |
| `v3_float_round` | 金额计算回退到 float + `round` | 6 failed, 39 passed | `1.005x1`/`2.675x1` 舍入、reserve/release/批次台账汇总 | [v3_float_round.log](docs/evidence/variants/v3_float_round.log) |
| `v4_missing_org_filter` | 诊所读取与服务的机构过滤缺失 | 1 failed, 44 passed | 跨诊所读取/提交/取消返回 404 | [v4_missing_org_filter.log](docs/evidence/variants/v4_missing_org_filter.log) |
| `v5_unconditional_update` | 审核/pay 去掉版本与状态条件 | 6 failed, 39 passed | 非法状态审核、旧版本审核/pay、并发审核、双视口冲突页 | [v5_unconditional_update.log](docs/evidence/variants/v5_unconditional_update.log) |
| `v6_duplicate_reversal` | 取消每次重复写 release、丢失幂等 | 3 failed, 42 passed | 重复取消仅一次 release、已支付取消无副作用、有效转换 version 递增 | [v6_duplicate_reversal.log](docs/evidence/variants/v6_duplicate_reversal.log) |

### 手动应用补丁与选择目标目录

`scripts/run_target.*` 会自动处理以下步骤；需要单独检查时可手动执行：

在仓库根目录执行（临时目标目录可换到任意可写位置）：

```bash
cp -a starter /tmp/mendpaw-target
git -C /tmp/mendpaw-target init -q
git -C /tmp/mendpaw-target apply --whitespace=nowarn "$PWD/reference/solution.patch"
TARGET_DIR=/tmp/mendpaw-target docker compose up -d --build web
docker compose --profile test run --rm verifier
docker compose down -v
```

`docker-compose.yml` 的 `TARGET_DIR` 默认是 `./starter`，`verifier` 按 `BASE_URL=http://web:8000`、`DB_HOST=db` 访问被测 Web 与数据库；不需要修改任何测试或种子。

## verifier 覆盖范围（45 项）

| 分层 | 测试数 | 主要入口与不变量 |
| --- | --- | --- |
| 旧功能回归 | 9 | 登录与角色、诊所列表/创建/提交/取消、审核员批准/驳回/支付、CSV 导出、页面基本可用 |
| 金额与台账 | 14 | 5 组 `ROUND_HALF_UP` 参数；numeric 列类型与 version；reserve/release 金额与唯一性；批次已用/剩余、恰好用尽、超一分钱拒绝且无残留 |
| 迁移 | 1 | 独立临时数据库从 `claims 0001` + 旧浮点数据升级；金额回填、version 初始值、台账平衡、唯一约束 |
| 并发额度 | 2 | 真实 PostgreSQL 行锁交错；6 个独立会话/连接同时提交，只允许额度内成功且合计不超限 |
| 权限与版本 | 15 | 未登录 401、诊所 404 隔离、审核员限制、完整状态机、reject 写 release、version 递增与过期 409、并发审核仅一胜 |
| 查询上界 | 2 | 公开路由分页结果与固定 SQL 次数上界，批次汇总与 DB 一致 |
| 浏览器交互 | 2 | Chromium 在 1280×800 与 390×844 下提交旧审核页：409、冲突通知 `role=alert`、保留意见与焦点、显示最新状态、不自动重放 |

合计：旧功能回归 9 项 + 新契约 36 项；非 UI 43 项，UI 2 项。测试只通过真实 HTTP 会话、PostgreSQL 外部查询、浏览器与公开 Django 路由观察被测实现，不导入 `claims.money`/`claims.services` 等私有模块；迁移测试只固定 `claims 0001` 与最终无参数 `migrate`，不绑定具体迁移名。详见 [verifier/README.md](verifier/README.md) 与独立设计记录。

## 实测结果汇总

以下均为 Docker Compose 真实运行结果（不是估算）；日志为原始 pytest 输出逐字提取，保留命令、采集时间与退出码。

| 目标 | 结果 | 退出码 | 耗时 | 证据 |
| --- | --- | --- | --- | --- |
| starter 基线 | 25 failed, 20 passed | 1 | 63.11s | [baseline-docker.log](docs/evidence/baseline-docker.log) |
| 参考解 | 45 passed | 0 | 70.48s | [reference-docker.log](docs/evidence/reference-docker.log) |
| 替代正确实现 | 45 passed | 0 | 61.37s | [alternative-docker.log](docs/evidence/alternative-docker.log) |
| 六个残缺变体 | 全部 failed（1–6 项不等） | 均为 1 | 48–104s | [docs/evidence/variants/](docs/evidence/variants/) |

参考解在最终同步 worker 配置下连续三次全量通过（另两次分别为 45 passed in 55.42s 与 38.59s；最新日志为 70.48s）。早期 gthread 配置在一次压力测试中曾出现单次连接重置，随后改用同步 worker、延长 keep-alive 并增加 backlog；本次交付的最终配置以最新日志为准。

## 独立复核与真实边界

- verifier 由接收独立任务的工程师子代理在隔离上下文中编写：设计输入仅为 [TASK.md](TASK.md)、[starter/](starter/) 与仓库构建/运行清单，未读取 `reference/`、`alternatives/`、`variants/`；其记录见 [docs/review/verifier-independent-review.md](docs/review/verifier-independent-review.md)。
- 这是独立上下文与独立实现，不是外部第三方机构审计；工程师的本地 starter 自测使用本地 Python 与开发服务器，正式 Docker 结果由交付阶段在最终配置上实跑并归档到 [docs/evidence/](docs/evidence/)，文末补记列明了两者关系。
- 已覆盖边界与未覆盖边界（例如未逐一穷举字段长度、分页非数字参数、并发取消压力等）在独立设计记录第 7 节如实列出，不将未测项目声称为已保证。

## 来源、许可与修改约束

- 来源与素材链：[PROVENANCE.md](PROVENANCE.md)。原创代码与工程文件采用 [MIT License](LICENSE)；题面、说明与合成数据采用 CC BY 4.0；第三方依赖许可清单见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 做题时保留既有 `0001_initial` 迁移及其字段语义，只新增迁移；不修改 `verifier/`、`reference/`、`variants/` 来规避测试；不伪造或删改失败用例，不把真实 PostgreSQL/HTTP 替换为内存或 SQLite 假实现。
- 题目数据全部为合成演示数据；种子登录码仅用于本地教学运行，不是任何线上服务凭据。
