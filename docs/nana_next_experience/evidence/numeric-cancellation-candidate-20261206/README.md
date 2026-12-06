# S9/S10 混合数值相消的隔离对照

[实测] 基线 `4397682df3142c85d4c04789cc805064dbf4c249`。原 S9 已有小数求和从截断修复到独立审查的案例，本次继承其候选入口和主持体。现役原 G 求和方法与原 S9 修复后的候选对普通小数得到同一个正确值 `0.75`。两组受控输入重现大整数相消时丢小数，分别得到 `0.125` 和 `-0.0625`，精确结果为 `0.375` 和 `0.0625`。原 `NAIVE_SUM` 同样失败。原 `monitor` 记录两个反证并停用旧技能。

[实测] 对只含可表述小数残差的本地任务，隔离候选把整数项与小数残差分别累计。旧可信进程使用标准库 `Fraction` 独立计算期望，候选只收到输入。原 `CodeSkillService` 完成提案、三个输入的真实 bwrap 独立执行回执与原审查。审查后第四个输入才交给原 `monitor`，大整数自身多出的 1 也被保留，结果 `1.375`。直接 `math.fsum` 能通过前两条相消反例，在这一条得到 `0.375`。原候选包无安装权限。隔离退役、同主体重启后，该候选无法调用，普通小数仍可用原方法计算。候选退役后混合精度缺口仍在。

只验证了一项局部结构差额。普通小数复用原方法已足够，补小数截断经验也没有解决整小数混合相消。实测支持一个有限的数值机制候选，S10-C05/C06 的 Core 深改和底座自演化资格继续开放。未取得真实生活中的数值任务回执、通用数值域资格或候选发布资格。实际模型、外部动作和新授权均为 0。

- [原始回执](receipt.txt) SHA-256 `66b296daa57b818f952070f0c493100a814da34d44e7be4d4dc9ed4925240954`
- [复验脚本](test_numeric_cancellation.py) SHA-256 `fe23378daac61c7dd5ec71255406b2dbf631ae72d58bc22d4909c95b23107856`
- 原完整候选源 SHA-256 `a5b4ee5cc384211d0291efff73278f3926f1209de183fdd88839d30e7ed819d1`
- 首次候选局部赋值遭原 AST 合同拒绝，改为原允许的表达式。第二次复验夹具停在 schema 12 缺认知表，最终使用 schema 13。失败日志 SHA-256 分别为 `b5609d83d3841e53653938fa943189b9d68dae54cb9c7238e00728e9522369d6` 与 `15f9790b6edf1bb54130880583a0d6c0149e9e85c15bb7ba24e2a1ae894dd0b0`。

复验使用已有 Python 测试环境及可用的 bwrap，从仓库根目录运行。

```sh
PYTHONPATH=src:tests PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q -s -p no:cacheprovider docs/nana_next_experience/evidence/numeric-cancellation-candidate-20261206/test_numeric_cancellation.py
```
