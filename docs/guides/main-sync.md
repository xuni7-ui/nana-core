# 向 main 同步现役源码

GitHub Actions 的 **Nana main source sync** 每周检查 A 的 `dev/nana-core-next-experience-codex` 与 B 的 `dev/nana-space-unified-candidate-b`。也可从 `main` 手动运行，查看落后提交的固定 SHA 和数量。出现差额时，下一次维护合并以该记录为入口。[同步检查](https://github.com/xuni7-ui/nana-core/actions/workflows/nana-main-sync.yml)

1. 从最新 `origin/main` 建独立同步分支。固定本批审查通过的 A 头和 B 联合头，并核对需要继承的平台变更。若上游正在验证，可先记录差额，验收后再进同一条同步线。
2. 用普通合并保留来源提交。遇到冲突，保留独立产品目录、单一主体和原契约。原始验证证据保存在对应来源提交，素材须有公开分发依据。
3. 对 `main` 开 PR，注明本批 SHA、保留在原分支的事项和验证结果。运行 PR 的公开源码检查、现有相关 CI，以及 Core、客户端或交付链实际受影响的定向验证。对素材运行 `python3 -m tools.nana_quality.check_public_assets`。
4. 用 GitHub 的普通 merge commit 合入，保留来源祖先。核对 GitHub 默认分支、README、安装入口和远端 HEAD。若需回退，提交普通 revert PR。CURRENT 与生产按各自交付流程审批。

同步检查使用只读权限。A 和 B 继续维护其原分支，合并范围以每次 PR 为准。
