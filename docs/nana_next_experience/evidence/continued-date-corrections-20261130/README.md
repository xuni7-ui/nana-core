# 会话接续中的简短日期纠正

S2、S6 进阶，Core 源码 0fb200ef。两条已经绑定到同一未回答会话的消息可以明确修改旧的笔记日期。支持受控用例中的 “Not yesterday, today.”、“今天，不是昨天。” 和 “Actually, today.”。仅拒绝旧日期时，原 C 请求澄清。独立消息中的 “Today.” 和普通关键词补充保留原有上下文判断。

连续三条的用例证明，第二条的日期纠正会延续到第三条的关键词补充。跨午夜队列中的原日期和新纠正各自绑定自己的收件时间。合并三条输入仍为三次 INTERPRET 和一次 SOCIAL。测试模型由开发环境回环提供。 [旧版反例](before.txt) · [69 项 Core 相关回归](regression.txt) · [2 项队列跨午夜验证](queued.txt) · [2 项 HTTP 接续复验](http.txt)

此增量已完成源码验证。上一个受控联合候选是 b6f82f86，单独 Core 安装候选是 1123fc51。Nana Space 的 Web、Android 与软件体验由 B 精修，A 提供版本、接口和现有证据。 [A → B 交接](../../CODEX_B_QUEUE.md)
