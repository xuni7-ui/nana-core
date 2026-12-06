# Nana 独立维护候选

维护程序使用系统 Python 标准库，可单独复制 `maintain.py`。浏览器访问独立的回环端口。它不需要 Nana Space Web、网关或主体进程在线才可打开。默认启动不会访问外部模型、启动 Nana 或变更主体数据。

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

参数换成目标机器的已登记路径和原有会话范围。维护页地址为 `http://127.0.0.1:18767/`，机器可达时也可以通过既有 SSH 本地转发访问。服务仅监听 IPv4 回环，校验 Host 及模型调用的 Origin。按本机操作员入口部署，公开暴露需另接认证通道。HTTPS 测试网关可显式传入可信 `--gateway-ca`，本地代理后的 HTTP 网关不需要该参数。

同机 Ollama 服务应单独启动，独立于 Nana 的网关、Core 和 Provider。下面的模型单元模板监听 11435，与常见的 Nana 本地模型端口 11434 分开。维护程序只连接回环端口，同意分析后才在本机推理。首次请求按 Ollama 配置加载权重，输出完成后卸载权重，Ollama 服务继续在线。模型建议留在当前维护进程内，事故日志仅记录脱敏观测和模型结果状态。即使模型在加载、故障或返回超时，状态页继续可读。

## 观测与恢复

进程每轮记录网关、原 Core 健康、磁盘压力和十域观测变更。S4 核对原进程健康，并通过现有控制通道实际查询只读状态。响应超时保留为待核实。S1–S3 与 S5–S9 使用原只读 Inspector 的有限 PUBLIC 证据；空记录、权限不足或读失败不等于域故障。S10 可读原 Supervisor 的当前选择记录，仍需由原宿主验证版本完整性、回退与谱系。日志只保留当前和上一份，每份约 128 KiB。

十域表忽略 Inspector 的占位记录和无出处的关系推导。S1 独立标记身份可读。S4 单列原 Supervisor 的停机标记，标记缺失或版本不明时显示待核实。S5 显示本次窗口最新公开认知请求状态及可用的 UTC 创建时间，S7 显示原 Inspector 的本机待核验行动总数，S8 显示窗口内有效公开方法记录数（最多读取四条）。这些值不会附请求、行动或学习记录 ID。一次认知请求结果无法证明供应商可用性，学习记录数也不能推断队列积压。

S8 另读取同一 PUBLIC 范围的原公开学习队列。区分已到期等待、未到期、运行、暂停、阻塞及结果待核验，只统计仍有来源支持的原 `LEARNING` 工作。此读数覆盖配置范围，和个人学习记录窗口独立。读取失败或超过 32 个候选时保留待核实。计数只报告调度事实，已到期也可能仍在等待原运行器判断；维护程序不会推进、重试或更改任务。

`--gateway-port` 指向原网关的宿主监听。可用 `--ingress-port` 配置独立的本机代理监听，使用相同 Host。代理启用 TLS 时传入 `--ingress-ca`。此探针只读回环，不代表互联网客户端的 DNS、TLS 或连通性，也不会触发恢复。

对于已经登记并获准启动的 **systemd 用户网关单元**，使用相同诊断参数将 `serve` 换为 `start-gateway`，再加 `--gateway-unit nana-gateway.service`。仅原监听端口拒绝连接且 systemd 明确报告 `failed` 才提交一次启动。正常人工停止、正在运行、端口已有其他响应或来源不确定均拒绝提交。通过 `verify-gateway` 读取同一尝试并核对原单元和监听。以相同参数重复查询可读回最近已核验回执，即使网关之后离线。缺少绑定的旧未知尝试交给原宿主管理员核验。

Core 的恢复仍遵守原 Supervisor、停机标记及待核验回执。网关恢复后沿用原管理入口；维护模型和维护程序都没有直接启动副本、删除数据库、改权重配置或重放请求的入口。整机、电源或网络入口失效时，需要异机探测或已有设备管理通道。

可将下面的用户单元模板保存到本机用户 systemd 配置。两者之间无 Nana Core 依赖。维护服务与 Ollama 建议由操作员分别启用和验证。若机型资源有限，优先选择与正常 Nana 推理错峰的本地模型。

隔离复现和目标宿主验收见 [宿主复测](HOST_REHEARSAL.md)。
