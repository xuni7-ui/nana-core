# 手机求救闭环验收

S4/S7 Advanced。手机求救与原 Nana Space 各有独立入口。维护通过双向 TLS 和登记的操作者证书启用，关闭原网关时仍可读取脱敏状态。网页的恢复操作只调用原登记网关的宿主启动，完成前后仍由原 Supervisor 持有 Core、停机标记和授权。浏览器显示的网关回执首先证明原网关监听恢复。原 Space 的真实通信另有登录、消息提交、原回执及可见回复证据。

原尝试已登记、处理锁仍被恢复或核验占用时，重连会看到「原恢复或核验正在处理，结果尚未核实」。处理结束但原效果仍无确认时，显示「恢复结果待核验」，继续查同一编号。确认后显示「历史恢复回执」和原网关监听核实结果，另列「当前试聊」。收到可试聊提示后，在原 Nana Space 发一条消息确认实际回复。

已有单次恢复和 mTLS 证据继续适用。本次独立对照用 390px Chromium、原维护 mTLS 入口和受控单元，故意断开首次请求的回复连接。重连时三种状态可区分，全程只分派一次。 [回执](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/verification.json)

## 隔离复现

使用匹配的 portable 离线安装包、原已构建 Nana Space 资产和本仓库。需要 OpenSSL、Node、已有 Playwright 与 Chromium。测试用临时 CA、服务和客户端证书路径均在私有工作目录。只开放本机环回，从 390px 的 Chromium 访问，未提供公网预览。

```sh
bundle=/absolute/path/to/installed/nana
work=$(mktemp -d /tmp/nmr.XXXXXX)
docker-init -s -- "$bundle/.venv/bin/python" -B -I \
  tools/nana_first_life_android_v2/maintenance_phone_probe.py \
  --bundle "$bundle" --web-root /absolute/path/to/compiled/nana-space \
  --work "$work/run" --chromium /usr/bin/chromium \
  --playwright /absolute/path/to/node_modules/playwright/index.mjs
```

`docker-init -s` 用于回收失去网关父进程的原 Core，见 [宿主复测](HOST_REHEARSAL.md)。隔离探针实际运行原 BFF、原 Supervisor、原 Core、独立维护 HTTPS、固定 Web 和浏览器。只替代用户单元状态与分派，在收到一次请求后受控丢掉确认，稍后打开相同的原网关。磁盘保护通过测试探针注入低空间信号，未耗尽真实磁盘。主动停机维持、只断代理、未知回执、挂起日程的核对分开记录。临时日志和证书私钥留在私有工作目录，仅共享例程最终脱敏输出。

## 获准宿主最低复测

Android 的证书准备、导入、选择与撤权步骤见 [Android 操作者证书](ANDROID_OPERATOR_CERT.md)。

按 [README](README.md) 配置独立维护 TLS 证书和已授权设备，确认网关和代理断开时维护路径仍可达。核实真实注册的用户网关单元与绑定地址，分别演练入口单断、人为停机、原网关故障及服务恢复。在真实手机验证证书安装、可达性和一条授权测试消息。保留原 Supervisor 及业务回执，收集精简脱敏结果并确认维护进程重启后还能读回。只有 Docker 生命周期的宿主沿用其原管理通道；此次浏览器动作不接 Docker socket。整机失联、外部路由和用户单元开机自启独立验收。

回退时停止维护服务并保留其私有状态目录，恢复原单位文件与原证书登记。回执未知时保留原待核验尝试，由原宿主处理并核对后再恢复入口。主体、模型配置、现役网关凭证及发布目录均由原宿主维护。

## Core 控制待核实

网关可达、Core 进程存在且控制请求超时时，维护页保留「Core 控制待核实」并停用网关恢复按钮。先在原宿主核对 Core 进程、控制通道和已有回执。若原宿主已标记保持停机，先核对原 STOP 回执。已有 `UNKNOWN` 回执时保留该回执并查清实际效果。控制响应恢复后，等待新的观测确认 Core 就绪，再看「当前试聊」。若后续观测确证原进程已退出，按原宿主的停机标记、磁盘与授权条件处理。

原 `RESTART` 要先得到停机结果，原 Supervisor 的自动监控针对进程退出。活着但没有响应的 Core 仍需由获准宿主操作者核实。独立维护入口的权限保持为原登记网关的启动。
