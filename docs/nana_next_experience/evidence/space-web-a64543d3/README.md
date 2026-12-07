# Space a64543d3 · 聊天模型回执 Web 候选

固定 Web `a64543d3cbd8b5ebc413cb2923eabb810b39acb9`，Space 子树 `bbae8e2aa1a2949d8fbf3e16762ce2280ddb0f5b`。合批包含 `17735244` 的未派发拒绝入口及 `a64543d3` 的单条用量未知提示。Core、独立维护与回退沿用 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24` 的原包，Core SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。 [原 Core 工艺](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

390px Chromium 从原 HTTPS BFF 加载了新归档的 HTML 和 LiveSpace 模块。使用原 DEV 回环夹具与受控路由，在前端预检通过后、首个 POST 送达网关前，由夹具通过原配置服务停用该路由。网关返回 `PROFILE_DISABLED`、`REJECTED` 和 `dispatch_happened=false`；同编号回执可原样读回。浏览器查看模型设置，在夹具恢复路由后回到同一会话和草稿。手动发送只产生一条 Core 输入，受控端只收到 INTERPRET 和 SOCIAL 两次请求。原 VERIFIED 回执及界面均显示实际返回的 `same-text-model`，单条用量和费用显示未知。浏览器没有配置写入或自动重发。此轮只运行这条链路，真实模型、账单、签发与真机仍待验。 [原网关脱敏回执](receipt.json)

## 从固定入口复验

1. Web 沿用 [d1664baa 的锁定构建与归档命令](../space-web-d8b75e63/README.md#固定-web-复建)，将 `revision`、`checksums` 和 `output` 分别换成上述 Web SHA、本目录 [SHA256SUMS](SHA256SUMS) 的绝对路径和新输出目录。使用 Node 24.22.1 与 npm 11.9.0。一轮离线构建，归档保留在隔离工作区，仓库提供固定源码与摘要。
2. 校验并解出原 Core 及新 Web。使用 Core `e47bab4b` 的独立检出及固定开发 Python 依赖，在只有回环接口的网络命名空间执行以下命令。变量取绝对路径，`core_package` 指原 Core 解包根，`web_root` 指新 Web 解包出的 `nana-space-web`，`web_project` 指已按锁文件安装 Playwright 的 Space 目录，`evidence` 指本目录。

   ```sh
   cd "$core_checkout"
   test "$(git rev-parse HEAD)" = e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
   export PYTHONPATH="$core_package/src:$PWD" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
   work=$(mktemp -d /tmp/nmr.XXXXXX)
   "$py" -B tools/nana_first_life_android_v2/dev_serve.py \
     --work "$work/local" --web-root "$web_root" --port 14375 --synthetic-sequence &
   gateway=$!
   trap 'kill -TERM "$gateway" 2>/dev/null || true; wait "$gateway" || true' EXIT
   for _ in $(seq 1 150); do
     test -s "$work/local/target.json" && break
     kill -0 "$gateway" 2>/dev/null || exit 1
     sleep .1
   done
   node "$evidence/browser.mjs" "$work/local/target.json" "$web_root" "$web_project" "$py"
   kill -TERM "$gateway"
   wait "$gateway"
   trap - EXIT
   jq '{roles, surface_events:.counts.surface_events, real_provider_calls}' "$work/local/sequence-report.json"
   ```

   结束后核对角色为 INTERPRET 与 SOCIAL、Core 输入事件一条、真实模型请求零。仅保留脱敏输出。
