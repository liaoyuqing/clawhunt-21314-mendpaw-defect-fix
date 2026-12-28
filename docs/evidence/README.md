# 实测证据（docs/evidence）

本目录只保存真实 Docker 运行的 verifier 结果；原始完整捕获文件（包含镜像构建与容器编排输出）保留在交付工作目录，不放入公开仓库。下列日志由原始捕获逐字提取 pytest 结果段，保留了命令、采集时间、退出码；未改写断言、未删失败用例。

采集环境见 [environment.txt](environment.txt)：Docker 29.10.1 / Compose v5.8.1；容器 Python 3.12.16、Django 5.1.15、gunicorn 23.0.0（同步 4 worker）、PostgreSQL 16-alpine。

## 结果矩阵

| 目标 | 补丁 | pytest 结果 | 退出码 | 耗时 | 日志 |
| --- | --- | --- | --- | --- | --- |
| starter 基线 | 无 | 25 failed, 20 passed | 1 | 63.11s | [baseline-docker.log](baseline-docker.log) |
| 参考解 | `reference/solution.patch` | 45 passed | 0 | 70.48s | [reference-docker.log](reference-docker.log) |
| 替代正确实现 | `alternatives/alt_serializable/solution.patch` | 45 passed | 0 | 61.37s | [alternative-docker.log](alternative-docker.log) |
| v1 无行锁 | base + `variants/v1_no_row_lock.patch` | 3 failed, 42 passed | 1 | 48.52s | [v1_no_row_lock.log](variants/v1_no_row_lock.log) |
| v2 无事务先读后写 | base + `variants/v2_python_check_no_transaction.patch` | 2 failed, 43 passed | 1 | 64.44s | [v2_python_check_no_transaction.log](variants/v2_python_check_no_transaction.log) |
| v3 float 舍入 | base + `variants/v3_float_round.patch` | 6 failed, 39 passed | 1 | 48.19s | [v3_float_round.log](variants/v3_float_round.log) |
| v4 缺机构过滤 | base + `variants/v4_missing_org_filter.patch` | 1 failed, 44 passed | 1 | 69.28s | [v4_missing_org_filter.log](variants/v4_missing_org_filter.log) |
| v5 无条件更新 | base + `variants/v5_unconditional_update.patch` | 6 failed, 39 passed | 1 | 103.53s | [v5_unconditional_update.log](variants/v5_unconditional_update.log) |
| v6 重复冲正 | base + `variants/v6_duplicate_reversal.patch` | 3 failed, 42 passed | 1 | 92.86s | [v6_duplicate_reversal.log](variants/v6_duplicate_reversal.log) |

## 关键观察

- starter 基线：9 项旧功能回归全部通过；25 项新契约测试失败，包括金额舍入、numeric 列类型、旧浮点迁移、行锁与压力并发、跨诊所访问、状态机/version、冲突页面与查询上界。
- 参考解与替代实现使用完全不同的并发控制（行锁 vs `SERIALIZABLE` + 重试），在同一 verifier 下均为 45 passed，证明测试不绑定参考解的内部实现。
- 六个变体每个只引入一类缺陷，每一个都至少被一条契约测试捕获；失败计数与捕获测试见各日志。
- 参考解在最终同步 worker 配置下连续三次全量通过：最新日志为 70.48s，另两次为 55.42s 与 38.59s。早期 gthread 配置在一次 6 线程压力用例中出现一次 `ConnectionResetError(104)`；随后改为同步 worker、延长 keep-alive、增加 backlog，并让 verifier 启动脚本等待服务就绪，最终两次全量均通过。
- 可复现命令、依赖与预期输出见仓库根 [README.md](../../README.md)；独立复核记录见 [docs/review/verifier-independent-review.md](../review/verifier-independent-review.md)。
