# 独立维护宿主复测

## 换账号接续

- **当前交接。** 从 `dev/b-pr45-maintenance-handoff` 独立检出。维护单文件固定于 `418a1400`，配原 `e47bab4b` Core。`6997ef58` 的 S4 停机提示与 `418a1400` 的 S5/S6 历史证据区分，均有使用受控探针的原 HTTPS/mTLS 定向证据。以下 Core 离线实装、真实短挂起和长租约记录沿用各自固定提交，长租约证据对应 `0bdb1369`。 [维护单文件](https://github.com/xuni7-ui/nana-core/blob/418a14008829af4e5746b196f36edf42b22a0a21/packaging/portable/maintenance/maintain.py) · [Core 离线实装证据](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-history.json) · [短挂起与采样过期](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-stall.json) · [长挂起与租约](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-expired-lease.json)
- **现场待验。** 获准后，宿主先用原账户只读核对实际单元、入口、主体和账本，再确认原 Supervisor 的现场监控与获准恢复回执。使用已获准 Android 真机和登记证书，从受信入口确认系统选证、同编号回执可读、撤权后旧证书拒绝。恢复后若要验聊天，走原 Space 会话并核对真实回复回执。证书、私钥和现场账本留在其原授权通道。 [宿主最小核对](#获准宿主只读核对) · [Android 真机最小复测](ANDROID_OPERATOR_CERT.md#宿主签发与最低复测) · [Space 交接](https://github.com/xuni7-ui/nana-core/blob/dev/b-pr42-space-handoff/apps/nana-space/docs/HANDOFF.md#恢复开发)

在仓库根目录提取单文件。操作仅生成本地隔离副本，Core 和维护服务按原现场流程安装。

```sh
umask 077
payload=$(mktemp)
git show 418a14008829af4e5746b196f36edf42b22a0a21:packaging/portable/maintenance/maintain.py > "$payload"
printf '%s  %s\n' b61286045440e628ac6ac63b48ee932a10a3c8b10e0710a46d74a5c706d07cd7 "$payload" | sha256sum -c -
```

## 固定便携配套

复用固定 `e47bab4b` 的 Core 归档和原解包器。若没有旧归档，在原固定检出按[联合包工艺](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md#配套与复建)准备原 19 个锁定轮子，仅执行 Core 步骤 `python3.12 -B tools/nana_portable_cloud/build.py --revision e47bab4b5c2fb0850e450ca6bfed37ce12b12f24 --wheels "$wheels" --output "$output" --feature HOST_VAULT --feature NANALINK --feature PUBLIC_VIDEO_FRAMES`。Web 和 APK 沿用已有候选。

在仅有回环网络的隔离环境，从 B 维护分支的仓库根目录执行。本次使用 `unshare --user --map-current-user --net --keep-caps bash` 建立隔离 shell，再用 `ip link set lo up` 启用回环。准备 Linux x86_64、符合原包要求的 CPython 3.12 和 OpenSSL。以下 `core_tar` 与 `unpacker` 分别指原归档与原解包器的绝对路径。

```bash
set -euo pipefail
umask 077
py=$(command -v python3.12)
work=$(mktemp -d)
printf '%s  %s\n' 43cae88c58ea6db1e5e5226807ae00f6ab06281f0a801ef4a0832e1b2428cdf7 "$unpacker" | sha256sum -c -
"$py" -I -B "$unpacker" "$core_tar" --destination "$work/core" \
  --sha256 89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67
(cd "$work/core" && sha256sum -c SHA256SUMS && ./install.sh "$py" && ./nana preflight)
mkdir "$work/maintenance"
git show c733c28f63c4ff0e9db1a511c693d54e86c29544:packaging/portable/maintenance/maintain.py > "$work/maintenance/maintain.py"
printf '%s  %s\n' ec5234ee3a97d15391ede88e9a28d75cd699396b786ba89377aaf8cfa2765ce4 "$work/maintenance/maintain.py" | sha256sum -c -
"$work/core/.venv/bin/python" -B -I tools/nana_first_life_android_v2/maintenance_portable_history_probe.py \
  --bundle "$work/core" --maintenance "$work/maintenance/maintain.py"
```

该探针在新建 DEV 主体上启动原 Core、原网关和独立维护 HTTPS，只读核对原出口。先取正常页面，再隔离模拟轮转日志无法读取。可传 `--receipt` 指向上一轮同绑定的隔离演练回执。本次实测以该既有回执作逐字对照，缺原文件时，复验默认使用同格式合成旧回执。现场只执行后面的获准宿主核对。 [脱敏结果](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-history.json)

## 复验真实 Core 卡顿和采样过期

复用上文已安装的 `e47bab4b` Core。用 `git show 9b2abd1e:packaging/portable/maintenance/maintain.py` 提取当时的维护文件到 `$short_stall_payload`。在仅有回环网络的隔离 shell 内执行，使用上一轮同登记绑定的隔离 `last-gateway.json`，以及已有 Space 依赖中的 `playwright/index.mjs`。回执和操作者证书留在原私有目录。以下路径变量均指隔离制品或测试依赖。

```sh
"$installed_core/.venv/bin/python" -B -I tools/nana_first_life_android_v2/maintenance_portable_history_probe.py \
  --bundle "$installed_core" --maintenance "$short_stall_payload" \
  --receipt "$previous_isolated_receipt" --stall-playwright "$playwright_entry"
```

试验在新 DEV 主体上以 pidfd 短暂挂起原 Core，从原 mTLS 页面读到控制待核实与同编号历史回执。随后在租约内恢复同一进程，暂持原事故账本锁阻断新采样发布。缓存过期时页面提示待核实，释放锁后才按新采样显示就绪。全过程浏览器只走 GET。正式宿主、Android 系统选证及公网资格沿用下文。 [脱敏证据](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-stall.json)

## 复验超过 Core 租约的挂起

沿用上面的 Core、mTLS 和原隔离回执。当前候选维护程序的 SHA256 为 `40374d805a640858094eae4790b2b60db1e99bffdad97129848e6fd266f35bcf`。在上述命令中将 `$short_stall_payload` 换成顶部提取的 `$payload`，在命令末尾追加 `--lease-maintenance-sha256` 及该摘要。夹具观察原 Supervisor 状态和只读控制，保持自动监控未启用，等待租约实测过期后用 pidfd 撤销隔离挂起。

进程仍在且原租约过期时，先核对原进程、租约和未决回执。退出后以当前就绪信号为准，Supervisor 的历史 `RUNNING` 记录仍可能保留。若原宿主尚未恢复，在确认停机标记、磁盘和相关回执后，才由获准操作者使用现有管理路径。复验只取证，现场自动监控和授权启动链留待正式宿主。 [长挂起脱敏证据](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/portable-expired-lease.json)

## 复现实验

从候选固定提交构建、校验并离线安装原 portable 包。用同一提交的源码与安装包执行下列命令。工作路径必须尚不存在，父目录需私有、路径需足够短以容纳 Core 的 Unix 控制套接字。

```sh
bundle=/absolute/path/to/installed/nana
work=$(mktemp -d /tmp/nmt.XXXXXX)
"$bundle/.venv/bin/python" -B -I \
  tools/nana_first_life_android_v2/maintenance_topology_probe.py \
  --bundle "$bundle" --work "$work/probe"
```

若隔离执行器的 PID 1 不回收孤儿子进程，在上述 Python 命令前加 `tini -s --` 或 `docker-init -s --`。原 Docker 拓扑使用 `init: true`。在无回收器的环境里，杀掉 BFF 后原 Core 退出可能留下僵尸 PID，原 Supervisor 会将停机结果保留为待核实。准备真实子进程回收机制后重新跑隔离实验，保留待核实回执。

实验使用原 Core、原 BFF、原固定转发器和维护进程。使用独立 DEV 主体与回环监听，以受控方式丢失启动确认。单元状态和启动分派由测试替身提供，实验不覆盖真实 systemd 开机、Docker 退出策略或公网代理。只共享标准输出的脱敏验收结果，当地故障诊断可检查私有工作目录的进程日志。

## 获准宿主只读核对

在已经获准的隔离宿主和原维护账户下操作。先确认以下四项，再进入后面的现场演练。

1. **独立入口。** 从实际运行的维护单元核对 `MainPID` 和 `ExecStart`。若单元配置已修改，核对原账户可读的该 PID 启动参数。按实际 `--listen`、`--port`、`--operator-host` 核对入口。手机 mTLS 用已登记私网 HTTPS 地址和信任材料，只读打开 `/` 与 `/status`。固定明文回环地址仅适用于实际配置为明文的单元。
2. **身份。** 在可信本机以 `openssl x509 -in operator.pem -outform DER | sha256sum` 核对登记的操作者叶证书。用原网关配置中的 `binding.subject_id`、`binding.lineage_binding` 与同一主体的原认证状态比对，并核对维护 `--home` 指向该配置的 `home`。网关暂不可用时，可在原网关的账户与命名空间使用原网关程序和原 `--config` 加 `--check-only`，核对 `READ_ONLY_BINDING_CHECKED`。省略凭据及实时模型、平台授权参数。S1 显示身份记录可读时，另核对这组绑定。只在本地比对，记录脱敏结果。
3. **现役目标。** 对照原配置的 `host_state`、维护 `--gateway-state` 和实际网关监听，Docker 拓扑核对宿主发布端口。由该状态目录的 `supervisor.json.active_release` 查原登记 `releases` 的 `root` 与 `source_commit`，和维护 `--bundle` 的实际解析路径、对应发布目录的 `runtime.json` 对照。同时以原认证 bootstrap/status 核对当前 Core 的 `process_ready`、`owner_managed` 和 `owner_epoch`。S10 读取到版本选择记录只表示登记可读。当前 owner 无法核实时，现场记录待核实。
4. **原账本。** 从维护进程实际 `--state` 核对 `incidents.jsonl`、轮转的 `incidents.previous.jsonl`、待核验 `pending-gateway.json` 和最近已核验 `last-gateway.json`。原网关业务回执由网关 `host_state/operations.json` 持有。只读预检用 GET 页面与 `/status`，核对同一尝试编号、历史确认记录时间和本次采样。若现场已出现事故账本无法读取，记录历史确认时间缺失与仍可读取的回执和当前观测。保留原始文件，现场勿注入账本故障。「查询原恢复回执」是可能结转待核验账本的 POST，留给获准的现场核验环节。

mTLS 的只读示例。以下变量分别填入实际维护单元、登记 HTTPS 地址、信任 CA 和获准的客户端证书。客户端私钥文件留在本机。

```sh
systemctl --user show "$nana_maintenance_unit" -p MainPID -p ExecStart
curl --fail --silent --show-error --cacert "$nana_maintenance_ca" \
  --cert "$nana_operator_cert" --key "$nana_operator_key" "$nana_maintenance_origin/status"
```

`4147563f` 是断线重连回执的固定证据点，受控单元只分派一次。原隔离 mTLS、Core 连续性和回执证据继续适用。 [重连回执](../../../docs/nana_next_experience/evidence/maintenance-reconnect-receipt/verification.json)

现场记录分三步。获准的原维护账户在已登记用户网关单元上恢复后，核对 `active`、原监听，以及同一尝试编号的 `GATEWAY_START_VERIFIED` 与 `last-gateway.json`。Android 操作者用获准设备和登记证书，从受信私网 HTTPS 打开原维护页，选证后读到同一编号。页面提示「当前可试聊」时，再用原 Space 的已授权会话发一条测试消息，核对可见回复和同一消息编号的原 `VERIFIED` 回执。验实际模型时再核对回执的 `result.route.returned_model_id`。缺少实际回复或返回模型证据时，分别保留相应待验项。 [手机求救](PHONE_RESCUE.md) · [Android 选证和撤权](ANDROID_OPERATOR_CERT.md#宿主签发与最低复测)

## 获准的隔离 Linux 宿主

1. 在实际由 systemd 引导的隔离 VM 上准备独立 DEV 数据、离线依赖与固定候选。用 `cat /proc/sys/kernel/random/boot_id` 记录启动标识。按 [README](README.md) 配置 `nana-maintenance.service.example`，替换路径和 Host，使用独立维护账户的 `~/.config/systemd/user/nana-maintenance.service`。网关指向宿主实际发布端口，本机入口代理使用单独的端口。若该账户确需在登录前运行，由获准宿主管理员配置 linger 并检查 `loginctl show-user <user> -p Linger`。没有 linger 时只验登录后自启。
2. 使用 `systemctl --user daemon-reload` 与 `systemctl --user enable --now nana-maintenance.service`。如果隔离环境已有可用本地模型，单独安装并启用 `nana-maintenance-model.service.example`，保留模型未启动的验收回合。用 `systemctl --user cat nana-maintenance.service` 确认独立单元，分别保存 `systemctl --user is-enabled nana-maintenance.service` 及[对应实际入口的只读状态](#获准宿主只读核对)。
3. 现役拓扑沿用原非 root Docker 网关的固定镜像、脱敏四卷和 `unless-stopped`，部署契约位于仓库 `deployment/first-life-v2/docker/README.md`。在隔离宿主启动已批准的 DEV 拓扑，使用同一份临时数据贯穿验收。随后重启隔离 VM，比对两次 boot ID、`journalctl --user -b -u nana-maintenance.service` 和 Docker 的本次启动状态。通过获准的独立管理通道读取维护页。若要求登录前自启，须在建立维护账户登录会话前取证。
4. 使用原管理入口启动 DEV Core，记下原 `START` 回执及主体标识、谱系、owner epoch。只停独立入口代理，保持 Docker 发布端口和 Core。确认维护页持续可读，代理报告失败或待核实，原网关及控制通道就绪，原 Core 的 owner 记录和 epoch 未变。恢复代理后复读原回执。若另一端未通过公网路径实测，只登记本机代理链路。
5. 在同一测试 VM 上故障注入中断 BFF 进程，先确保 Docker 故障重启策略已生效，避免使用 `docker stop` 模拟进程故障。记录实际维护页、容器启动变化和原宿主回执。Docker 整容器重启可能同时终止容器内 Core，此时按原 Supervisor 流程验证同一主体和谱系，以及有证据的 owner 代际。主动通过原管理入口 `STOP` 后再退出网关，验证原 `STOP` 回执可找回、停机标记持续生效。人工停止容器时，维护页继续响应；经原宿主批准重新启动容器后，比对 Core 停机标记和原回执。维护进程无需 Docker socket。

如果获准目标另有真实独立的 **systemd 用户网关单元**，使用该已登记单元复测第五步。只中断网关单元的主进程，由 `systemctl --user` 确认其真实失败状态。已自动恢复的单元直接复验原回执。持续失败且原网关监听明确拒绝连接时，以相同状态目录和启动参数执行 `start-gateway --gateway-unit <已登记单元>`，再用 `verify-gateway` 查询，重复查询须返回同一尝试 ID。人工停止使单元进入 `inactive` 后，启动请求必须被拒绝。仓库旧的系统级网关单元已被选定的 Docker 拓扑替代。

隔离进程曾观察到原网关退出后的 TCP `TIME_WAIT`。此时连接可能已经被拒绝，原端口仍不能立即绑定。若启动回执未知，核对单元日志、端口和原网关响应，按原宿主策略等候或处置，再查询该次尝试。此处没有修改原 BFF 的绑定策略；路由命名空间重建时是否复现由目标宿主取证。

保留脱敏的 boot ID 变化、真实单元状态、前后监听、主体连续性、执行回执和停机标记。整机失联时需要异机观测或已有带外管理。若回退维护候选，停止维护单元，保留其私有状态与回执，替换程序后重新启用维护单元；含未决回执时先核验，禁止用回退重放动作。Core、数据卷和网关配置继续由原宿主流程管理。
