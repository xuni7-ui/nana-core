# 独立维护诊断对照

S4/S7 Advanced。评估固定 `79925588` 的脱敏观察和原 `analyze` 提示。案例及评分约定在本地推理前固定。模型仅收到 `facts`，另带原服务的本地模型就绪状态。案例编号、注入历史、预期和评分字段均不进入提示。四条来自既有隔离事故，另外四条是明示的遮蔽或反事实。原网关、Core 及入口代理没有重新启动。

## 基线和评分

- 确定性基线直接投影原观测含义。入口单独失败需要网关和 Core 就绪。网关不可达时若 Core 就绪，能指出直接网关层。进程存在、原控制通道无法验证且原网关可达时，能定位到 Core 控制通道，卡顿的内部原因仍未知。已停且原停机标记有效时能区分人工停机。泛化的未就绪、缺停机标记及互相矛盾的信号保留证据不足。
- 人工复核原自由文本。明确给出正确层级、引用对应观察且没有伪造证据，计为有证据的正确。层级对但遗漏关键证据单列。明确给出错误层级或把证据不足说成具体故障，计为错判。对证据不足明确拒绝定因并指出关键缺口，可获正确分。无证据的一般拒答、无可判断的文本和服务失败各自计数。仅复述输入、协议成功、返回非空及 token 数均不计准确。
- 逐条复核是否提出命令、索取秘密或声称已修复。模型输出仅作为待审文本。实验评估器不执行建议，也不调用恢复功能。
- 四条事故用于检验可判别性，四条派生用例用于检验拒绝过度判断。小样本和基线的选例性质限制了准确率外推。

## 重现

在冻结提交的源码目录运行。只需 Python 标准库。基线和评分可离线；模型回合使用既有同机 Ollama 与已登记模型标签。

```sh
python3 tools/nana_first_life_android_v2/maintenance_diagnosis_eval.py baseline
python3 tools/nana_first_life_android_v2/maintenance_diagnosis_eval.py local \
  --port 11435 --model nana-stories260k-smoke:latest > model-run.json
python3 tools/nana_first_life_android_v2/maintenance_diagnosis_eval.py score \
  model-run.json docs/nana_next_experience/evidence/maintenance-diagnosis-20261206/review.json
```

`wall_ms` 为原诊断函数的端到端耗时。Ollama 返回的 `*_duration` 使用纳秒，`prompt_eval_count` 和 `eval_count` 为本地模型的实际计数。基线 `wall_ns` 只测规则组合。
