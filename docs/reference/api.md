# API 参考

Nana Space 使用版本化的 `/api/nana-space/v2`，由原 Core 的 BFF 暴露。先建立与现有主体绑定的会话，再读取视图或按该操作提交请求。授权、修订、租约代次以及幂等键由现有契约核对。遇到 UNKNOWN 时读取原回执。

- 生成契约与 TypeScript 映射。[Schema](../../contracts/nana-space-live-v2/) · [客户端](../../apps/nana-space/src/data/v2.ts)
- 平台事件、账号绑定和原投递回执。[NanaLink 契约](../../src/nana_core/nanalink/contracts.py)
- 更新实现后使用现有 Schema 生成器验证变更。[开发指南](../guides/development.md)
