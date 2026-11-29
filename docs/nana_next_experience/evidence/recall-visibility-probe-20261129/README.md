# 有界判断既有稀疏检索路径

固定基线 `a0a16196`。只有稀疏候选分支需要判断可见记录是否超过 512。以同一作用域、实体、隐私、生命周期及有效性条件检测第 513 行，保留精确诊断计数和下游检索排序。0、1、511、512、513、514 六种边界与旧判定一致。

使用既有 20 万条隔离合成库的磁盘副本 `/workspace/nana-preserved-200k-20261114/self.db`，SQLite 3.53.1，只读 immutable。相同 `scope='bench'`、`entity_id='bench'`、`privacy_class='PROJECT'`、ACTIVE 及 CURRENT/UNASSESSED/DISPUTED 过滤，可见 124653 条。旧 SQL `SELECT count(*)` 对照 `SELECT 1 ... LIMIT 1 OFFSET 512`，各 21 次同条件暖读，近似 VM 指令约 498700 → 2000，中位约 7017 → 25 微秒。测量只覆盖判定查询，不外推总检索延迟、真实账单或旧 20 万规模验收。27 项关联回归，真实模型 0。
