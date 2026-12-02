# 开发与验证

## 准备环境

从[现役源码](../../README.md#开始使用与开发)建立独立工作树。Core 使用实际绑定 SQLite 3.51.3
或更新版本的 CPython 3.12。已有合格解释器时可直接使用 `venv`。
现役 CI 用 `uv python install 3.12.14` 获取独立解释器。
在仓库根安装 Core 与固定测试依赖：

```sh
uv venv --python 3.12.14 .venv
uv pip install --python .venv/bin/python -r requirements-core-dev.lock
uv pip install --python .venv/bin/python --no-build-isolation -e .
.venv/bin/python -m nana_core.life --help
```

可选宿主依赖由便携构建器的 feature 定义和 `requirements-nanalink.lock` 固定。
按[独立运行指南](independent-life.md)启动隔离实例。
Web 与 Android 使用 [Nana Space 开发入口](../../apps/nana-space/README.md)。

## 找源码和既有能力

按[源码地图](../architecture/source-map.md)查询权威入口，再读取实际提交的目录、
模块依赖和直接调用方。索引只解析 Git 对象和 Python AST，适合在读取实现前筛选文件。

```sh
python3 -m tools.nana_quality.source_index
python3 -m tools.nana_quality.source_index --path src/nana_core/continuity --files
python3 -m tools.nana_quality.source_index --module nana_core.continuity.context_budget
python3 -m tools.nana_quality.source_index --domain S8
```

可加 `--revision COMMIT` 对比旧提交。`--domain` 读取冻结矩阵中的标准、来源与测试路径。
部分克隆中，历史文件大小缺失时显示为 `null`，摘要的 `bytes` 是本机可知大小的合计。路径分类反映仓库用途，便携白名单反映构建输入。
依赖结果包含明确的绝对和相对导入，动态加载、间接调用、外部部署与真实活跃度需沿实际入口核对。
删除兼容项前检查 SDK 发现、安装清单、运行工具、历史恢复和外部消费者。

## 定向验证

| 改动 | 优先运行 |
|---|---|
| Core 契约和持久化 | `tests/offline_continuity`、`tests/continuous_self` 或 `tests/continuous_runtime` 中对应项 |
| 十域因果和迁移 | `tests/person_self`、`tests/world_loop`、`tests/portable_subject` 中受影响项 |
| 平台和插件 | `tests/nanalink`、`tests/living_release_v4` 中对应通道 |
| BFF、Web 或 Android | `tests/first_life_android_v2` 和 Nana Space 的 `npm test`、`npm run build`、相应 Playwright 配置 |
| 便携构建和交付 | `tests/engineering_quality/test_boundary.py`、`tests/portable_cloud_runtime`、[交付核验](deliveries.md) |
| 容量与性能 | 使用现有 benchmark 命令，对同一数据、预算和宿主测量基线与候选 |

用 `PYTHONPATH=src:. .venv/bin/python -m pytest -q <路径>` 运行定向检查，
保证从测试启动的子进程也能导入工程。完整资格还会验证 SQLite 3.46.1 隔离、
原生工具、受控沙箱、安装与回退。命令与固定依赖见[原回归工作流](../../.github/workflows/nana-next-qualification.yml)。
本地查看与 CI 相同的受影响测试清单可运行
`python3 -m tools.nana_next_experience.qualification.affected_tests --base COMMIT`。

解包后用包内 Python 的 `-I -B` 执行 `tools/nana_first_life_android_v2/installed_gateway_probe.py`，
显式传入 `--bundle`、新建的 `--work` 路径及 `--output`。支持反馈的候选可加 `--check-feedback`，
旧包可继续使用原默认检查。变更脚本后将源文件复制到 `tools/nana_next_experience/qualification/verify-dev.py`。
该文件是可独立分发的同内容入口，沿用默认检查反馈的行为，CI 检查两份文件逐字节一致。

## 扩展入口

- 模型接入复用 `ProviderConfigService` 和 `RuntimeProviderFactory`。实际调用遵守已有隐私、预算及 UNKNOWN 规则。
- 平台适配器使用 [NanaLink SDK 与适配器指南](../nanalink/adapter-development.md)。宿主批准的 entry point 和账号通过原 Core owner 接入。
- 客户端使用 [v2 Schema](../../contracts/nana-space-live-v2/)和现有 BFF。Android 只桥接设备侧能力，共用 Web 构建及契约。
- 历史 AstrBot 宿主适配见[存档](https://github.com/xuni7-ui/nana-core/blob/748cd0bed6f8be1fb6286919d58f54829e04d7bb/docs/archive/legacy-platforms/README.md)和[第三方来源](../../LICENSES_AND_PROVENANCE.md)。

## 安装名称和升级

新用法以 `nana-core` 和 `nanalink` 两个命令为入口。当前 Python 分发仍安装为 `nana-core-offline`，这样既有环境可原位更新元数据而不与另一分发争用 `nana_core` 文件。`python -m nana_core.life`、`python -m nana_core.nanalink` 与原受控命令继续可用。未来 `nana-core` 分发需要发布支持迁移时，先备份原主体并在单独虚拟环境验证；一个环境只安装一个提供 `nana_core` 的分发。迁移解释器和命令时使用同一个受控 home 路径。

既有源码材料清单继续使用原路径名、摘要与 ID。有限的原批准文档在产品树中的新位置保留原字节；原路径无法提供匹配内容时，Core 读取对应副本并再次验证已有摘要。需要更早的其他文档版本时，从原提交恢复对应输入。[历史恢复](../reference/history.md)
