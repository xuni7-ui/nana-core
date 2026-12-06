# 独立维护宿主复测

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

## 获准的隔离 Linux 宿主

1. 在实际由 systemd 引导的隔离 VM 上准备独立 DEV 数据、离线依赖与固定候选。用 `cat /proc/sys/kernel/random/boot_id` 记录启动标识。按 [README](README.md) 配置 `nana-maintenance.service.example`，替换路径和 Host，使用独立维护账户的 `~/.config/systemd/user/nana-maintenance.service`。网关指向宿主实际发布端口，本机入口代理使用单独的端口。若该账户确需在登录前运行，由获准宿主管理员配置 linger 并检查 `loginctl show-user <user> -p Linger`。没有 linger 时只验登录后自启。
2. 使用 `systemctl --user daemon-reload` 与 `systemctl --user enable --now nana-maintenance.service`。如果隔离环境已有可用本地模型，单独安装并启用 `nana-maintenance-model.service.example`，保留模型未启动的验收回合。用 `systemctl --user cat nana-maintenance.service` 确认独立单元，分别保存 `systemctl --user is-enabled nana-maintenance.service` 和 `curl --fail http://127.0.0.1:18767/status` 的结果。
3. 现役拓扑沿用原非 root Docker 网关的固定镜像、脱敏四卷和 `unless-stopped`，部署契约位于仓库 `deployment/first-life-v2/docker/README.md`。在隔离宿主启动已批准的 DEV 拓扑，使用同一份临时数据贯穿验收。随后重启隔离 VM，比对两次 boot ID、`journalctl --user -b -u nana-maintenance.service` 和 Docker 的本次启动状态。通过获准的独立管理通道读取维护页。若要求登录前自启，须在建立维护账户登录会话前取证。
4. 使用原管理入口启动 DEV Core，记下原 `START` 回执及主体标识、谱系、owner epoch。只停独立入口代理，保持 Docker 发布端口和 Core。确认维护页持续可读，代理报告失败或待核实，原网关及控制通道就绪，原 Core 的 owner 记录和 epoch 未变。恢复代理后复读原回执。若另一端未通过公网路径实测，只登记本机代理链路。
5. 在同一测试 VM 上故障注入中断 BFF 进程，先确保 Docker 故障重启策略已生效，避免使用 `docker stop` 模拟进程故障。记录实际维护页、容器启动变化和原宿主回执。Docker 整容器重启可能同时终止容器内 Core，此时按原 Supervisor 流程验证同一主体和谱系，以及有证据的 owner 代际。主动通过原管理入口 `STOP` 后再退出网关，验证原 `STOP` 回执可找回、停机标记持续生效。人工停止容器时，维护页继续响应；经原宿主批准重新启动容器后，比对 Core 停机标记和原回执。维护进程无需 Docker socket。

如果获准目标另有真实独立的 **systemd 用户网关单元**，使用该已登记单元复测第五步。只中断网关单元的主进程，由 `systemctl --user` 确认其真实失败状态。已自动恢复的单元直接复验原回执。持续失败且原网关监听明确拒绝连接时，以相同状态目录和启动参数执行 `start-gateway --gateway-unit <已登记单元>`，再用 `verify-gateway` 查询，重复查询须返回同一尝试 ID。人工停止使单元进入 `inactive` 后，启动请求必须被拒绝。仓库旧的系统级网关单元已被选定的 Docker 拓扑替代。

隔离进程曾观察到原网关退出后的 TCP `TIME_WAIT`。此时连接可能已经被拒绝，原端口仍不能立即绑定。若启动回执未知，核对单元日志、端口和原网关响应，按原宿主策略等候或处置，再查询该次尝试。此处没有修改原 BFF 的绑定策略；路由命名空间重建时是否复现由目标宿主取证。

保留脱敏的 boot ID 变化、真实单元状态、前后监听、主体连续性、执行回执和停机标记。整机失联时需要异机观测或已有带外管理。若回退维护候选，停止维护单元，保留其私有状态与回执，替换程序后重新启用维护单元；含未决回执时先核验，禁止用回退重放动作。Core、数据卷和网关配置继续由原宿主流程管理。
