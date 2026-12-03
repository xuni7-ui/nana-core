# 辅助核验材料兼容原成长回流

S8 Advanced、S4 持续运行。[实测] 原 G 独立评价产生的课程和复用回执可以同时依赖一份辅助核验清单。旧版把所有来源合格的 JSON 都当成对象，从 `LifeApplication.tick`、原 D collector 到 `growth_life.project` 实际触发 `AttributeError`。使用原学习配置及真实核验结果，旧版定向 1 失败。

成长机会现在只对 JSON 对象检查策略回执或私密执行结果的限定键。JSON 列表仍保留为课程的支持来源，原独立策略评价适用，撤回该辅助来源仍停止由其支持的成长投影。验证中的两项不同事实是合格方法真实完成新材料、来源撤回后不再进入机会窗口。私密授权、方法资格和事实可信度规则沿用。

`tests/independent_life/test_runtime.py` 与 `tests/lived_growth/test_work.py` 共 17 通过。受控制品回执另有一次桌面实际 TLS 话题边界通过，沿用 B `50fb334b` Web 和已安装 `58d422f`，无模型派发。它不代表成长修复已经进入同一归档。全部仍是受控验证。

`tests/controlled_hands/test_application.py` 辅助回归 5 通过，覆盖实际动作效果、回执、迁移与撤回。首次夹具目录超出 Unix socket 路径限制，改用短目录重跑，测试与限制均未修改。
