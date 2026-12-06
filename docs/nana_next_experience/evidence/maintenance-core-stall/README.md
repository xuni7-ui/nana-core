# Core 卡顿隔离补验

S4/S7 Advanced。继承 PR #45 的 `8d3f87c9` 与已安装的 Core/BFF `af8c525c`。证书换发、网关退出及 390px 闭环沿用原证据。本轮的维护程序摘要及结果见 [机器可读证据](verification.json)。

- [实测] 仅暂停自有 DEV Core 的真实进程。内核状态为停止运行，原 BFF 仍可用，认证后的 bootstrap 返回 200。独立双向 HTTPS 同一快照显示 `gateway=REACHABLE` 与 `runtime=LIVE_CONTROL_UNVERIFIED`，页面给出核对原宿主与原回执的步骤。网关恢复按钮禁用。
- [实测/替身] 直接提交带有效表单确认值的旧网关恢复请求，实际可达探针阻挡启动。真实 TLS、原 BFF 和 Core 实际运行，单元状态替身只返回 `failed`，没有进入启动分支，也没有创建尝试回执。
- [实测] 用已有 `HOST_ADMIN` 会话和原确认接口只提交一次 Core `RESTART`。冻结期间原 Supervisor 不能核实停止，回执为 `UNKNOWN`，原 owner 未更换。撤掉本次测试施加的暂停后，同一 owner 恢复控制响应，停机标记仍为已设置，原 `RESTART` 回执仍为 `UNKNOWN`。没有再提交宿主动作。初版只等待旧进程退出而超时，最终探针改为核对当前 owner 及控制通道。
- [实测] 通过原已认证消息 API 提交一条合成消息并读回 `VERIFIED`，原 Core 返回离线确定性回复。主体、谱系、PID 归属、owner epoch 和同一条待执行日程保留。模型调用为零。
- [未验] 该结果证明受控暂停可撤销及会话路径恢复。真实宿主遇到 Core 仍失去响应时，原 Supervisor 的自动监控和正常重启契约仍需宿主条件。独立维护入口没有新增 Core 重启动作。真机、目标宿主和外部链路保留原验收边界。 [操作者步骤](../../../../packaging/portable/maintenance/PHONE_RESCUE.md#core-控制待核实)

## 复现

此探针只使用新建的私有 DEV 主体、临时证书及回环。以已安装的 `af8c525c` 解释器运行，`--maintenance` 默认取当前固定源码。命令需在具备 Linux pidfd 支持的非 root 环境执行。

```sh
bundle=/absolute/path/to/installed/nana
work=$(mktemp -d /tmp/nms.XXXXXX)
docker-init -s -- "$bundle/.venv/bin/python" -B -I \
  tools/nana_first_life_android_v2/maintenance_core_stall_probe.py \
  --bundle "$bundle" --work "$work/run"
```
