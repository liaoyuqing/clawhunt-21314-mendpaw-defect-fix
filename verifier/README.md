# MendPaw 黑盒 verifier

本目录是独立的黑盒验收测试，只通过以下入口观察被测实现：

- 真实 HTTP 会话（requests + Django session/CSRF），访问 `/accounts/login/` 与全部公开 API / 页面 / CSV；
- PostgreSQL 外部状态（psycopg），以及用于迁移与并发用例的独立连接/临时数据库；
- Playwright + Chromium 浏览器页面交互；
- 查询次数用例仅通过 Django 公开 URL 路由与 `django.test.Client` + `CaptureQueriesContext` 统计 SQL。

不导入 `claims.money`、`claims.services` 或任何其他私有实现模块，不绑定参考解的迁移名（除固定的 `claims` 0001 与最终 `migrate`）、私有函数名、模板 class 或响应多余字段。

## 文件

| 文件 | 作用 |
| --- | --- |
| `tests/support.py` | HTTP/CSRF 会话、DB 查询、临时批次、API 辅助函数、manage.py 子进程 |
| `tests/conftest.py` | 环境变量、会话 fixtures（dana/rowan/mara）、独立批次 fixture 与可选清理 |
| `tests/test_legacy.py` | 旧功能回归（starter 与正确实现都应通过） |
| `tests/test_money_ledger.py` | 金额四舍五入、numeric 列类型、提交/驳回/取消台账、批次汇总、额度边界 |
| `tests/test_migration.py` | 独立临时数据库：`claims 0001` + 旧浮点数据 → 最新迁移 → 类型/回填/version/唯一性 |
| `tests/test_concurrency.py` | 行锁确定性交错 + 6 线程压力并发额度 |
| `tests/test_permissions_versions.py` | 未登录/越权/跨机构、审核员限制、状态机、版本乐观锁、并发审核 |
| `tests/test_query_bounds.py` | `/api/claims/` 与 `/api/batches/` 的分页与 SQL 上界 |
| `tests/test_review_ui.py` | 1280×800 / 390×844 下审核页版本冲突交互（Playwright） |

## 环境变量

| 变量 | 容器默认 | 本地示例 |
| --- | --- | --- |
| `BASE_URL` | `http://web:8000` | `http://host:18081` |
| `DB_HOST` / `DB_PORT` | `db` / `5432` | `host` / `5432` |
| `DB_NAME` / `DB_USER` | `mendpaw` / `mendpaw` | `mendpaw_verify` / `mendpaw` |
| `DB_PASSWORD` | 空（trust） | 空（trust） |
| `DB_ADMIN_NAME` | `postgres` | `postgres` |
| `TARGET_APP` | `/app` | `...\repo\starter` |
| `TARGET_PYTHON` | 当前解释器（容器为 `python`） | `...\.venv\Scripts\python.exe` |

迁移测试需要对 `DB_ADMIN_NAME` 数据库有 `CREATE DATABASE` 权限（容器内 `mendpaw` 为 superuser）并能终止/删除临时库；临时库名为 `mendpaw_verify_mig_<12位小写hex>`，测试结束在 `finally` 中清理。

## 运行

容器内使用仓库脚本：

```bash
bash /repo/scripts/run_verifier.sh
```

本地示例（先准备测试库并运行被测实现的 migrate + seed_demo，再启动 Web）：

```powershell
$env:BASE_URL='http://host:18081'
$env:TARGET_APP='...\repo\starter'
$env:TARGET_PYTHON='...\.venv\Scripts\python.exe'
$env:DB_HOST='host'; $env:DB_PORT='5432'
$env:DB_NAME='mendpaw_verify'; $env:DB_USER='mendpaw'
$env:PYTHONDONTWRITEBYTECODE='1'
& $env:TARGET_PYTHON -m pytest -p no:cacheprovider -q verifier/tests
```

只跑非浏览器用例：`--ignore=verifier/tests/test_review_ui.py`。

## 说明

- 测试假定种子账号 `dana/rowan/mara`（演示码 `mendpaw-demo`）和种子机构/批次已存在，不重置全局 seed；临时批次使用随机唯一 code，并在测试后尽力删除其核销单/台账/批次。
- 金额输入均通过 JSON 字符串传递，避免客户端浮点误差；审核/pay 的 `version` 均取当前值（先 GET 或使用成功响应的最新 version）。
- 浏览器用例默认使用 Playwright 自带 Chromium；本地若浏览器 revision 不在缓存中，可用可选环境变量 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指向本机 Chromium 做自测，容器内无需设置。
- 本目录不包含也不读取参考解、替代解、变体或实现者笔记。
