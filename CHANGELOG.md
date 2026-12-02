# 版本变更

## 未发布

- 独立 Core 和连接器的命令统一为 `nana-core` 与 `nanalink`。已有的 Python 分发名称和原入口保留升级兼容。
- Nana Space 按对话、记忆、模型、连接、生活与运行操作组织。AstrBot 官方兼容适配器由 NanaLink 提供。
- 早期宿主、研究与历史证据可按 [固定提交](docs/reference/history.md) 恢复。

- 源码候选从固定 Git 提交恢复历史交付。原 CURRENT 的组件和校验方式沿用现役交付分支。
- Core 上下文契约和计量可独立导入。旧导入入口、JSON 结构和持久化协议继续兼容。
- 便携构建批量读取确切提交的 Git 对象。NanaLink 减少同一事件的重复摘要与队列遍历。
- 增加按实际提交生成的源码索引，沿用现有 CI 增加增量 Python 和制品边界检查。

已交付版本、源码、清单与回退入口见[交付指南](docs/guides/deliveries.md)。
分阶段开发和资格历史见[工程账本](PROJECT_BRAIN/11_CHANGELOG.md)。
