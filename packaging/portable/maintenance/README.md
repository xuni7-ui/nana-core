# Nana 独立维护候选

维护程序使用系统 Python 标准库，可单独复制 `maintain.py`。默认入口只监听回环。独立手机入口使用双向 HTTPS，可经已有私网访问。无需 Nana Space Web、网关或主体进程在线才可打开。默认启动不会访问外部模型、启动 Nana 或变更主体数据。

## 同机启动

```sh
python3 -I /opt/nana-maintenance/maintain.py serve \
  --state /private/nana-maintenance \
  --gateway-port 18765 --gateway-host space.example.org \
  --bundle /opt/nana-core/current --home /private/nana-subject \
  --gateway-state /private/nana-gateway \
  --scope project-work --entity project-user \
  --model your-local-model --model-port 11435
```

参数换成目标机器的已登记路径和原有会话范围。上述本机入口为 `http://127.0.0.1:18767/`，仅监听 IPv4 回环，也可经已有 SSH 本地转发访问。服务校验 Host 及模型调用的 Origin。HTTPS 测试网关可显式传入可信 `--gateway-ca`，本地代理后的 HTTP 网关不需要该参数。

## 手机求救入口

在隔离或已批准的宿主上为维护入口准备独立服务器证书及用于签发操作者证书的 CA。将符合手机访问名称的服务器证书链安装在宿主，并通过现有可信渠道给获准操作者配置客户端证书。应通过可信渠道安装或验证手机所需的服务器 CA。以下参数追加到维护单元原 `serve` 命令，填入宿主的实际私网 IPv4 和证书 DNS 名称。

```sh
--listen 192.168.50.10 --operator-host rescue.example.org \
--operator-cert /private/nana-maintenance/server.pem \
--operator-key /private/nana-maintenance/server.key \
--operator-ca /private/nana-maintenance/operator-ca.pem \
--operator-fingerprint <操作者叶证书DER的64位SHA256>
```

手机经已授权私网路由访问 `https://rescue.example.org:18767/`。纯 HTTP 固定只监听 `127.0.0.1`，不得添加公网端口转发。HTTPS 端同时检查证书链及登记的叶证书指纹，接受指定 Host。网页动作校验 Origin 和本进程的表单确认值。轮换证书或撤销访问时更新登记指纹并重启维护单元。私钥及客户端证书包留在各自受信位置。

给该实例同时配置原 `--bundle`、`--home`、`--gateway-state` 及已经获准的 `--gateway-unit`，才可用网页提交恢复。它只允许单次启动独立的已登记用户网关单元。提交时检查原监听已拒连、单元失败、Core 控制通道可用、原停机标记未设置且磁盘状态可用。已有待核验尝试会锁住启动。页面可查询同一尝试及最近脱敏事故。网关传输恢复后仍须在原 Nana Space 登录并实际聊天。对于现役只有 Docker 生命周期且无已登记用户网关单元的宿主，沿用原宿主控制路径，维护入口可提供观测。复现方式与实测范围见 [手机闭环验收](PHONE_RESCUE.md)。

同机 Ollama 服务应单独启动，独立于 Nana 的网关、Core 和 Provider。下面的模型单元模板监听 11435，与常见的 Nana 本地模型端口 11434 分开。维护程序只连接回环端口，同意分析后才在本机推理。首次请求按 Ollama 配置加载权重，输出完成后卸载权重，Ollama 服务继续在线。模型建议留在当前维护进程内，事故日志仅记录脱敏观测和模型结果状态。即使模型在加载、故障或返回超时，状态页继续可读。

## 观测与恢复

进程每轮记录网关、原 Core 健康、磁盘压力和十域观测变更。S4 核对原进程健康，并通过现有控制通道实际查询只读状态。响应超时保留为待核实。S1–S3 与 S5–S9 使用原只读 Inspector 的有限 PUBLIC 证据；空记录、权限不足或读失败不等于域故障。S10 可读原 Supervisor 的当前选择记录，仍需由原宿主验证版本完整性、回退与谱系。日志只保留当前和上一份，每份约 128 KiB。

若连续 45 秒没有完成新采样，状态页和 `/status` 将当前状态标为待核实，并保留最后采样时间。旧样本不能支持试聊或网关恢复提示，已有恢复回执仍可查看。完成新采样后恢复当前显示。

十域表忽略 Inspector 的占位记录和无出处的关系推导。S1 独立标记身份可读。S4 单列原 Supervisor 的停机标记，标记缺失或版本不明时显示待核实。S5 显示本次窗口最新公开认知请求状态及可用的 UTC 创建时间，S7 显示原 Inspector 的本机待核验行动总数，S8 显示窗口内有效公开方法记录数（最多读取四条）。这些值不会附请求、行动或学习记录 ID。一次认知请求结果无法证明供应商可用性，学习记录数也不能推断队列积压。

S8 另读取同一 PUBLIC 范围的原公开学习队列。区分已到期等待、未到期、记录标为运行中、暂停、阻塞及结果待核验，只统计仍有来源支持的原 `LEARNING` 工作。Core 停止时页面把仍可读的计数标为保留的队列记录。Core 状态待核实或队列探针无返回时分别提示。读数覆盖配置范围，与个人学习记录窗口独立；超过 32 个候选时数量待核实。维护程序只读计数。

`--gateway-port` 指向原网关的宿主监听。可用 `--ingress-port` 配置独立的本机代理监听，使用相同 Host。代理启用 TLS 时传入 `--ingress-ca`。此探针只读回环，不代表互联网客户端的 DNS、TLS 或连通性，也不会触发恢复。

对于已经登记并获准启动的 **systemd 用户网关单元**，使用相同诊断参数将 `serve` 换为 `start-gateway`，再加 `--gateway-unit nana-gateway.service`。仅原监听端口拒绝连接且 systemd 明确报告 `failed` 才提交一次启动。正常人工停止、正在运行、端口已有其他响应或来源不确定均拒绝提交。通过 `verify-gateway` 读取同一尝试并核对原单元和监听。以相同参数重复查询可读回最近已核验回执，即使网关之后离线。缺少绑定的旧未知尝试交给原宿主管理员核验。

Core 的恢复仍遵守原 Supervisor、停机标记及待核验回执。网关恢复后沿用原管理入口；维护模型和维护程序都没有直接启动副本、删除数据库、改权重配置或重放请求的入口。整机、电源或网络入口失效时，需要异机探测或已有设备管理通道。

可将下面的用户单元模板保存到本机用户 systemd 配置。两者之间无 Nana Core 依赖。维护服务与 Ollama 建议由操作员分别启用和验证。若机型资源有限，优先选择与正常 Nana 推理错峰的本地模型。

隔离复现和目标宿主验收见 [宿主复测](HOST_REHEARSAL.md)。

### S8 停机与队列记录的定向回执

在 `292adf98` 的合成状态中，页面同时显示 Core 已停和「运行中 1」。修正后，相同的只读输入显示 Core 已停、保留的队列记录及「记录标为运行中 1」。Core 无法核实时保留记录并提示待核实；探针无数据时隐藏计数。原历史恢复回执可读且逐字节保留，S10 仍显示未配置探针。定向验证未访问模型或调用宿主操作。正式宿主沿 [宿主复测](HOST_REHEARSAL.md)。

```sh
python -m pytest -q tests/first_life_android_v2/test_maintenance.py -k stopped_core_distinguishes_stored_learning_queue
```

### S8 实际进程停机与新观测

固定维护 `959440b0` 配已验安装 Core `c2681000`。在一次性 DEV 主体用原 Store 持久化一条合成 PUBLIC 队列记录，原 Core 进程由夹具主动停机和重启。390px Chromium 始终保留同一独立维护标签页，四次授权 mTLS GET 均为 200。停机时同一记录显示为保留的队列记录。原进程重新就绪后，页面在下一次采样前继续显示原停机观测和原采样时间，随后才依据新采样更新就绪。只读核对显示队列行、主体和谱系保持一致，S10 始终显示未配置探针。整轮零恢复调用、零模型调用。 [脱敏回执](../../../docs/nana_next_experience/evidence/maintenance-s8-stop/verification.json)

使用已校验的 `c2681000` 安装目录，以及原 Space 锁定依赖中的 Playwright。以下命令从本仓库根目录执行，变量均为绝对路径，`playwright` 指向 `node_modules/playwright/index.mjs`。

```sh
unshare --user --map-current-user --net --keep-caps sh -c '
  ip link set lo up &&
  test "$(ip -o link show | wc -l)" -eq 1 &&
  exec "$1/.venv/bin/python" -B -I "$2" --bundle "$1" --playwright "$3"
' sh "$bundle" "$PWD/tools/nana_first_life_android_v2/maintenance_s8_stop_probe.py" "$playwright"
```
