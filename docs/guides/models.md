# 模型接入

独立 Core 默认以 `OFFLINE_LIMITED` 运行。模型配置可从已连接的 Nana Space 模型中心查看。宿主选择模型档案、能力路由、允许的隐私范围与有限的请求预算，并通过显式凭据绑定启用实际调用。

候选预检读取配置与原 Core 能力，正式激活沿用原配置修订及回执。模型给出候选认识和措辞，SubjectLoop 与现有 Kernel 负责判断和授权。读取原请求回执确认未知结果。模型适配、限额与关闭条件见运行指南和源码地图。[运行指南](independent-life.md) · [源码地图](../architecture/source-map.md)
