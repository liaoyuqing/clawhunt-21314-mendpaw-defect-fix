# Third-Party Notices

本仓库不随附第三方源码或二进制文件；下列包在构建或测试时从 PyPI 公开源安装，版本由 [requirements.lock](requirements.lock) 与 [requirements-verifier.txt](requirements-verifier.txt) 固定。许可证名称取自各发行包元数据；具体全文以对应发行包或项目主页为准，不在本仓库重新授权。

## 运行依赖

| 包 | 版本 | 原许可证 | 项目主页 |
| --- | --- | --- | --- |
| Django | 5.1.15 | BSD-3-Clause | https://www.djangoproject.com/ |
| psycopg | 3.3.11 | LGPL-3.0-only | https://psycopg.org/ |
| psycopg-binary | 3.3.11 | LGPL-3.0-only | https://psycopg.org/ |
| gunicorn | 23.0.0 | MIT | https://gunicorn.org/ |
| whitenoise | 6.8.2 | MIT | https://whitenoise.readthedocs.io/ |

## 测试依赖

| 包 | 版本 | 原许可证 | 项目主页 |
| --- | --- | --- | --- |
| pytest | 8.3.4 | MIT | https://docs.pytest.org/ |
| requests | 2.32.3 | Apache-2.0 | https://requests.readthedocs.io/ |
| playwright | 1.49.1 | Apache-2.0 | https://github.com/microsoft/playwright-python |

## 传递依赖（版本见 requirements.lock）

| 包 | 版本 | 原许可证 | 项目主页 |
| --- | --- | --- | --- |
| asgiref | 3.14.0 | BSD-3-Clause | https://github.com/django/asgiref/ |
| sqlparse | 0.6.1 | BSD-3-Clause | https://github.com/andialbrecht/sqlparse |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| tzdata | 2026.6 | Apache-2.0 | https://github.com/python/tzdata |
| certifi | 2026.11.20 | MPL-2.0 | https://github.com/certifi/python-certifi |
| charset-normalizer | 3.5.3 | MIT | https://github.com/jawah/charset_normalizer |
| idna | 3.22 | BSD-3-Clause | https://github.com/kjd/idna |
| urllib3 | 2.8.1 | MIT | https://github.com/urllib3/urllib3 |
| colorama | 0.4.6 | BSD-3-Clause | https://github.com/tartley/colorama |
| greenlet | 3.1.1 | MIT | https://greenlet.readthedocs.io/ |
| pyee | 12.0.0 | MIT | https://github.com/jfhbrook/pyee |
| iniconfig | 2.3.1 | MIT | https://github.com/pytest-dev/iniconfig |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | https://packaging.pypa.io/ |
| pluggy | 1.7.0 | MIT | https://github.com/pytest-dev/pluggy |
| pip | 24.0 | MIT | https://pip.pypa.io/ |

## 容器镜像与浏览器

| 组件 | 固定引用 | 许可证说明 |
| --- | --- | --- |
| PostgreSQL | postgres:16-alpine | PostgreSQL License；镜像由 Docker Hub 官方库提供 |
| Python | python:3.12-slim-bookworm | PSF License 及 Debian 组件各自许可；镜像由 Docker Hub 官方库提供 |
| Chromium | Playwright 1.49.1 构建时下载的公开构建 | Playwright 为 Apache-2.0；浏览器组件许可见 Chromium 发行说明 |

## 版本与完整性

- 所有直接包版本在 requirements.txt、requirements-verifier.txt 与 requirements.lock 三处一致。
- 镜像构建时以 \`pip install -r ... -c requirements.lock\` 安装；\`playwright install --with-deps chromium\` 只下载对应公开构建。
- 本交付不包含或再分发上述第三方项目的修改版；如需审计，使用相同版本从 PyPI 或官方镜像仓库重新获取即可。
