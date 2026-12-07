# Space S1/S2 记忆重连原网关复验

固定 Web `bd44acdcf7e1bd9e31e1c97c2baf6ea6fffd8de9` 配原 Core `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`，使用原归档解包源码和原 HTTPS BFF。390×844 Chromium 的页面资源读取固定源码的 Vite live。API 请求均进入原网关，夹具没有替换投影响应。 [固定 Core 校验](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

一次性 DEV 主体先有一条 PUBLIC 和一条 PROJECT 记录。浏览器断线后保持原会话重连。夹具在同一网关收窄读取范围并持有原快照读锁。认证 bootstrap 正常确认同一主体、谱系和 owner epoch，真实 HTTPS 记忆 GET 在夹具限定的等候时间内无法完成，浏览器收到读取中断。页面显示记忆尚未核实，旧记录和「0 条可见记忆」都不出现。释放同一读锁后手动重读，原网关返回 CURRENT，仅含合法的 PUBLIC 记录。浏览器只发过初始会话认证 POST，重连及重读均无写请求。数据库相关记录数和原操作账本版本不变，无模型调用或外部操作。 [脱敏回执](verification.json)

## 定向复验

准备固定 `bd44acdc` 的 Space 目录及锁定 npm 依赖，固定 `e47bab4b` 的 Core 源码检出、配套 Core 归档解包后的 `src` 和含该固定版本开发依赖的 Python 3.12。需要 OpenSSL、Chromium 及能启用回环的隔离网络命名空间。用五个绝对路径分别指定新日志目录、Space 项目目录、Core 源码检出、配套解包 `src` 和 Python 可执行文件。最后一项是本复验目录。

```bash
logs=$(mktemp -d)
bash "$evidence/run.sh" "$logs" "$web_project" "$core_checkout" "$core_package/src" "$py" "$evidence"
```

只复验上面的记忆读取链路。脚本会终止本次 Vite 和原隔离网关进程。Web 归档、APK 和生产版本沿原交付。
