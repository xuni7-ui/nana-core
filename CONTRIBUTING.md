# 参与开发

从 [现役开发线](https://github.com/xuni7-ui/nana-core/tree/dev/nana-core-next-experience-codex)建立独立分支。
开始前读取 [AGENTS](AGENTS.md)、[冻结总纲](PROJECT_BRAIN/00_MASTER_FRAMEWORK.md)、
[能力矩阵](PROJECT_BRAIN/01_CAPABILITY_MATRIX.md)和[当前状态](PROJECT_BRAIN/09_STATE.md)。
新增行为先定位原入口、状态所有者和现有消费者。目录与依赖查询见[开发指南](docs/guides/development.md)。

## 变更与验证

- Core 复用原 Store、SubjectLoop、权限门和端口。扩展写入前核对身份、作用域、来源撤回和持久化兼容。
- 外部平台与模型通过原接口接入。Nana Space 使用版本化 BFF 契约。插件安装由宿主明确批准。
- Python 沿用 `pyproject.toml` 的 Ruff 配置。现有代码只格式化直接修改的范围。测试与生产行为分别验证。
- 提交记录影响范围和固定基线。PR 写清原消费者、契约差额、可复现验证与回退步骤。
- 引入第三方实现时登记上游固定版本、许可、改动和更新方法。交付包走[原交付入口](docs/guides/deliveries.md)。

测试使用合成数据和独立 home。生产记录、凭据、私有聊天和未授权的第三方素材不得进入提交或公开报告。
原创许可由维护者决定，已有第三方许可适用于各自目录和派生材料。 [来源登记](LICENSES_AND_PROVENANCE.md)

面向默认分支的现役成果按[主分支同步流程](docs/guides/main-sync.md)合入。
