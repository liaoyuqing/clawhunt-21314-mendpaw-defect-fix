# 来源与授权说明（Provenance）

## 1. 作品性质

MendPaw 绝育补助核销台是为“Django + PostgreSQL 缺陷修复”评测题而原创编写的虚构业务系统。MendPaw 基金会、Willow Creek 与 Juniper Lane 诊所、Dana / Rowan / Mara 账号、动物名、补助批次与全部交易记录均为合成数据，不来自真实诊所、真实动物医疗记录、生产数据库或任何第三方业务系统。

- 题面：本仓库作者原创，文件为 [TASK.md](TASK.md)。
- 初始工程与参考解：本仓库作者原创，初始工程在 [starter/](starter/)，参考补丁在 [reference/solution.patch](reference/solution.patch)。
- verifier：由独立上下文工程师仅依据 [TASK.md](TASK.md) 与 [starter/](starter/) 初始工程编写，设计记录在 [docs/review/verifier-independent-review.md](docs/review/verifier-independent-review.md)；未读取参考解，也未绑定参考解的私有函数。
- 替代正确实现与残缺变体：由独立实现者依据题面编写，分别位于 [alternatives/](alternatives/) 与 [variants/](variants/)。

## 2. 许可

- 本仓库原创代码与工程文件（含 starter、verifier、参考补丁、替代实现与变体）采用 [MIT License](LICENSE)。
- 题面文字、说明与合成数据（TASK.md、PROVENANCE.md、种子数据与文档）采用 Creative Commons Attribution 4.0 International（CC BY 4.0），允许用于 AI 模型训练、评测、修改、再分发与商业使用，须保留署名。
- 两类授权均不附加额外限制；允许为训练与评测目的改写、合并、再分发本题包。

## 3. 第三方依赖与素材

- 没有引入任何外部业务数据、真实图片、录音、手写材料、付费素材或第三方源码拷贝。业务逻辑全部原创。
- 运行时与测试依赖均为 PyPI 公开发行包和公开容器镜像，按各自原许可证使用；清单与版本见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [requirements.lock](requirements.lock)。这些依赖不被本仓库重新授权，本仓库也不随附其源码或二进制拷贝；部署时由包管理器/镜像仓库按原许可证提供。
- 公开镜像：\`postgres:16-alpine\`（PostgreSQL License）与 \`python:3.12-slim-bookworm\`（Python Software Foundation License 及 Debian 组件许可）；Playwright Chromium 由 [playwright==1.49.1](https://github.com/microsoft/playwright-python) 在构建时按 Apache-2.0 下载，浏览器自身许可见其发行说明。镜像与依赖均可在无本仓库作者账号的情况下从公共源获取。

## 4. 授权覆盖自查

- 无真实生产数据、有效凭证、个人隐私或无权对外交付的第三方内容。
- 所有账号均为本地演示账号，演示登录码仅用于本地教学运行，不是任何线上服务的凭据。
- 本项目不包含短信、支付网关、真实基金会接口、云主机或真实医疗合规流程，也不声称覆盖这些内容。

## 5. 素材溯源链

\`TASK.md\` → \`starter/\` 初始故障工程 → \`reference/solution.patch\` 参考解 → \`verifier/\` 独立验收测试 → \`variants/\` 六类残缺反例 → \`alternatives/\` 不同正确实现 → \`docs/evidence/\` 实跑日志。文件之间的指向与交叉引用在 [README.md](README.md) 中汇总。
