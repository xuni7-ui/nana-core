"""Workspace preparation contracts inherited from the historical Codex bridge.

Path matching and the preview specification are pure helpers.
"""

import fnmatch
import os
from dataclasses import dataclass, field
from typing import Sequence

DEFAULT_BUDGET_S = 900
DEFAULT_TEST_TIMEOUT_S = 300

HARD_DENY = (
    "*.env", "*credential*", "*secret*", "*_secrets/*", "**/.git/**",
    "*cookie*", "*.key", "*token*", "*SESSDATA*",
)


@dataclass
class TaskSpec:
    """Preparation data for an isolated development workspace."""
    task_id: str
    goal: str
    repo: str
    allow_paths: list[str] = field(default_factory=lambda: ["**"])
    deny_paths: list[str] = field(default_factory=list)
    test_command: str | None = None
    test_timeout_s: int = DEFAULT_TEST_TIMEOUT_S
    budget_s: int = DEFAULT_BUDGET_S

    def to_prompt(self) -> str:
        lines = [
            "你是一个工程编码助手。请在**当前工作目录**内完成下述任务。",
            "",
            "## 目标",
            self.goal,
            "",
            "## 硬性约束",
            "1. 只修改下列路径内的文件：%s" % ", ".join(self.allow_paths or ["(无)"]),
            "2. 禁止触碰任何凭据/密钥/环境文件，禁止新建配置文件写死密钥。",
            "3. 不要 git commit、不要 push、不要安装系统级依赖。",
            "4. 改动要最小化；能不改的文件不要改。",
            "5. 若任务无法完成，直接说明原因，**不要**伪造结果。",
        ]
        if self.test_command:
            lines += ["", "## 自检命令", self.test_command,
                      "（请在结束前自行运行一次，并报告真实输出。）"]
        return "\n".join(lines)


def _matches(path: str, patterns: Sequence[str]) -> bool:
    p = path.replace(os.sep, "/")
    for pat in patterns:
        if fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(p, pat.rstrip("/") + "/*"):
            return True
        if pat.endswith("/**") and p.startswith(pat[:-3].rstrip("/") + "/"):
            return True
        if pat.startswith("**/") and fnmatch.fnmatch(os.path.basename(p), pat[3:]):
            return True
    return False


def check_boundaries(changed: Sequence[str], spec: TaskSpec) -> list[str]:
    """Return any changed paths outside the allowed boundary."""
    bad: list[str] = []
    for f in changed:
        f = f.replace(os.sep, "/")
        if _matches(f, HARD_DENY) or _matches(f, spec.deny_paths or []):
            bad.append(f)
            continue
        if not _matches(f, spec.allow_paths or []):
            bad.append(f)
    return sorted(set(bad))
