# 固定 Core 68027084 安装及 B Web 联合回执

[实测] 原便携构建 Core `6802708419f2bdec4320a30a5843c21ef3c6d86e` 共 313 文件。SHA-256 `3cbb24fea1584eeb9269017adeeb653f3dd445d31744246176bcf73fa2c05114`。核验摘要、独立解包、离线安装和预检通过，实际 Python 3.12.14/SQLite 3.53.1。安装包包含 revision 443 至 445 的三项成长修复。

使用安装包解释器验证公开方法恢复、同主体重启及受限读取边界、辅助核验材料与撤回，共 3 项。核查加载的 149 个生产模块均在包内，一份合成课程夹具从同一固定源码单独加载供测试使用。

复用已核对的 B `50fb334b509472a44acfea23ec88a48343b029de` Web，Web SHA-256 `4ef7f7f748c37cdd908cd0f57b104a27ed493404cb2803dfdcbb5c30e091858e`。本机 TLS 双槽由原主管理，桌面 Chromium 两项通过。`68027084 → 58d422f9 → 68027084` 验证升级响应丢失后按原编号核验、只执行一次升级和一次回退、保留身份谱系及笔记。另一项验证未配模型不派发且尊重停止话题边界。旧同源四视口成绩见 [上一固定组合](../b-web-two-installed-core-20261203/README.md)。

未调用实际模型或真实平台账号，亦未操作实体设备。生产 CURRENT 沿原发布选择，真实资格保持开放。

## 下一项已复现的恢复证据差额

[实测] `a3a546cf`。在 `test_private_success_cannot_reactivate_a_public_method` 的相同原运行场景，让两条公开复验恢复策略。用 `MemoryService.forget` 撤回其中一条成功输入后，`open_learning.strategy('numbers', 'world', max_privacy_class='PUBLIC')` 在旧版仍返回方法。预期是失去独立证据资格时，此方法停止进入后续选择，仍可接受新的独立复验。已有反例撤回验证和本次安装证据不覆盖这个方向。

临时重现文件 `/tmp/nana-reval.F19NjY/withdrawal-repro/test_case.py`。重现时让原测试的 `assess('public-a', ...)` 返回源 ID，在成功恢复并验证原方法之后执行 `forget`，然后断言原策略选择为空。断言失败日志 SHA-256 `2d3ec9cf735df9d99f5526c96d1b81e0c6d15f71d55b842f0c759971103c8248`。失败实验未并入通过套件。
