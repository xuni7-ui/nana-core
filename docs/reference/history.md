# 历史源码与交付恢复

产品树的前一完整快照为 `748cd0bed6f8be1fb6286919d58f54829e04d7bb`。包含当时的源码、独立实验、早期 AstrBot 与 B站实现、原始验证文件和协作记录。可按固定提交创建独立工作树，原路径与字节保持可用。[固定历史树](https://github.com/xuni7-ui/nana-core/tree/748cd0bed6f8be1fb6286919d58f54829e04d7bb)

```sh
git worktree add --detach ../nana-history 748cd0bed6f8be1fb6286919d58f54829e04d7bb
```

在部分克隆可用 `git ls-tree` 盘点，或用 `git archive <commit> <path>` 仅取所需历史目录。早期封签、APK、镜像和兼容构建输入来自本次迁出前的原固定交付入口。运行旧部署工具时使用其对应版本与授权流程。[原交付、哈希和回退](../guides/deliveries.md)

[PR #43 的原重整账本](https://github.com/xuni7-ui/nana-core/blob/68fc6596/docs/nana_next_experience/REPOSITORY_REFOUNDATION.md)包含组合回归、性能测量及 A/B/C 接续证据。早期 AstrBot 补丁、Iris 派生资料及许可随各自原树保存。[第三方来源](../../LICENSES_AND_PROVENANCE.md)
