# B 已登记版本投影与原宿主管理权限

固定 B 联合分支 `50fb334b509472a44acfea23ec88a48343b029de`。采用 B `b1919ca8` 对 `bridge.py` 的五行投影，内容按原始 Git blob `ea40f6c2ae1f2ee8f8e15661b950940d6017ae0e` 实核。原宿主版本选择器只接受已登记版本的 ID 与源码 SHA。字段只进入已有宿主管理员权限的运行视图。读取未变更宿主所有者或操作账本，响应的执行权限依然为 false。

基线实际 HTTP 用相同客户端字段访问原视图，因缺少 registered_releases 失败。两项修订后定向回归通过，耗时 5.25 秒。确认凭据后从已登记版本切换到另一个登记 ID，再回退。同一受控 Core 目录的两个登记槽沿用同一主体与谱系，操作确实重新启动所有者。普通设备令牌在运行视图读取不到登记列表。原授权校验有效，生产环境未操作。

B 固定 Web 构建输入清单含 101 个 blob，现场 Git 可读 96 个，其余 5 个从 GitHub 连接器取得并逐项核对 Git blob SHA。之后执行器断线，Web 编译、真实浏览器，以及两份不同 Core 制品的联合切换尚未验收。继续用固定 B SHA 与本分支对照，保留此前 Core 包和生产 CURRENT 的各自资格。

定向测试为 `test_registered_release_options_use_the_existing_confirmed_same_subject_switch` 和 `test_native_exchange_origin_roles_revoke_and_injection`。原运行回执路径为 `/tmp/nana-b50-contract.yHiC8o/registry-before.txt` 和 `/tmp/nana-b50-contract.yHiC8o/registry-focused.txt`，路径随执行环境保留情况而定。旧版用新测试访问运行视图时报 `KeyError: 'registered_releases'`，修订后两项均通过。尚未执行真实模型、真机、跨日或生产验收。
