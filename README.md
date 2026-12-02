# Nana Core

Nana Core 是奈奈的独立 AI 主体运行时。她以同一身份持续运行，把记忆、经历、关注和学到的方法带到下一次选择。Nana Space 提供对话与管理界面，NanaLink 接入平台。不同窗口使用同一个主体。

- **持续生活。** 主体有自己的关注、后台机会和明确的人机交互边界。重启后由原 Store 和运行租约恢复。
- **可验证的成长。** 既有经验、独立检验和反例可以改变后来采用的方法。来源撤回后，相应的后继使用受限。
- **有来源的记忆。** Core 记录来源、时间和隐私范围，并提供更正、撤回、隔离备份及迁移入口。
- **可更换的模型与平台。** 模型提供认知与措辞，主体判断和行动授权由 Core 负责。Web、Android、Apple 候选、QQ 与 B站接入复用原主体。

## 快速开始

使用 CPython 3.12、SQLite 3.51.3 或以上，并启用 JSON 与 FTS5。下面用 `uv` 获取项目验证过的解释器。在已检出的源码根目录执行。

```sh
uv python install 3.12.14
uv venv --python 3.12.14 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/nana-core init --home /tmp/my-nana-core --project "$PWD" --sample-materials
.venv/bin/nana-core run --home /tmp/my-nana-core
```

首次 `init` 创建独立开发主体，之后使用同一目录运行。离线模式可体验状态、记忆和受限交互。选择 `--allow-local-artifacts` 可以另行启用批准材料的本地报告任务。正式制品、匹配客户端及哈希按交付索引选择。[运行指南](docs/guides/independent-life.md) · [便携安装](packaging/portable/docs/QUICKSTART.md) · [版本与发布](docs/guides/deliveries.md)

## 产品与扩展

| 目的 | 入口 |
|---|---|
| 查看主体、对话、设置模型与设备 | [Nana Space](apps/nana-space/) |
| 接入 QQ、B站、订阅源或开发第三方适配器 | [NanaLink](docs/nanalink/) · [插件 SDK](docs/nanalink/adapter-development.md) |
| 选择模型、配置授权并理解调用失败 | [模型指南](docs/guides/models.md) |
| 理解单一主体、十域和跨层调用 | [核心架构与源码地图](docs/architecture/source-map.md) |
| 使用 API、构建、部署及参与开发 | [文档](docs/) · [贡献指南](CONTRIBUTING.md) |

```text
src/nana_core/    主体、Store、调度、认知、学习与 NanaLink SDK
apps/nana-space/  Web、Android 和 Apple 客户端
plugins/          可选宿主适配器
contracts/        版本化的客户端 API 契约
packaging/        便携运行包与离线安装
deployment/      Nana Space 和 NanaLink 的宿主模板
docs/            产品手册、架构及开发参考
PROJECT_BRAIN/   冻结总纲与工程事实
```

用户的真实语义体验、平台账号、正式手机签名和升级依各版本回执验收。[工程状态](PROJECT_BRAIN/09_STATE.md) · [许可证与来源](LICENSES_AND_PROVENANCE.md) · [安全联系](SECURITY.md)
