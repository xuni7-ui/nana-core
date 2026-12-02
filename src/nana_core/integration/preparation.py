"""Prepare an isolated-workspace preview under the closed V1 capabilities."""

from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import Field

from ..contracts import CoreError, DTO, Invocation
from . import workspace_contracts


class EngineeringTask(DTO):
    operation: Literal[
        "inspect_repository", "read_file", "patch_file",
        "run_tests", "inspect_diff", "create_commit",
    ]
    path: str | None = None
    new_content: str | None = Field(default=None, max_length=16_384)
    test_id: str | None = None
    branch: str = Field(pattern=r"^dev/[a-zA-Z0-9_/-]+$")
    commit_message: str | None = Field(default=None, max_length=256)


class EngineeringPreparationPort:
    def __init__(
        self,
        workspace: str | Path,
        allow_paths: tuple[str, ...],
        test_targets: dict[str, tuple[str, ...]],
    ):
        self.workspace = Path(workspace).resolve()
        live = Path(__file__).resolve().parents[3]
        if self.workspace == live or live in self.workspace.parents:
            raise CoreError("LIVE_CORE_WORKSPACE_FORBIDDEN")
        if not self.workspace.is_dir():
            raise CoreError("ISOLATED_WORKSPACE_REQUIRED")
        self.allow_paths = tuple(allow_paths)
        self.test_targets = dict(test_targets)
        for path in self.allow_paths:
            self._path(path)
        for argv in self.test_targets.values():
            if (
                not isinstance(argv, tuple)
                or len(argv) < 4
                or argv[:3] != ("python", "-m", "pytest")
                or any(arg not in self.allow_paths or not arg.startswith("tests/") for arg in argv[3:])
            ):
                raise CoreError("ENGINEERING_TEST_TARGET_REJECTED")

    def _path(self, value: str | None) -> str:
        if not isinstance(value, str):
            raise CoreError("ENGINEERING_PATH_REJECTED")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or str(path) != value or "\\" in value:
            raise CoreError("ENGINEERING_PATH_REJECTED")
        sensitive = (".git", ".env", "secret", "credential", "token", "cookie", "password", "data_v4", "nana_core")
        if any(fragment in value.casefold() for fragment in sensitive):
            raise CoreError("ENGINEERING_SENSITIVE_PATH_REJECTED")
        target = self.workspace / path
        if any(part.is_symlink() for part in (target, *target.parents)):
            raise CoreError("ENGINEERING_SYMLINK_REJECTED")
        if self.workspace not in target.resolve().parents:
            raise CoreError("ENGINEERING_PATH_REJECTED")
        return value

    def prepare(self, task: EngineeringTask) -> dict[str, object]:
        task = EngineeringTask.model_validate(task.model_dump())
        paths = []
        if task.operation in {"read_file", "patch_file"}:
            path = self._path(task.path)
            if path not in self.allow_paths:
                raise CoreError("ENGINEERING_PATH_NOT_ALLOWED")
            paths = [path]
        if task.operation == "patch_file" and task.new_content is None:
            raise CoreError("PATCH_CONTENT_REQUIRED")
        if task.operation == "run_tests" and task.test_id not in self.test_targets:
            raise CoreError("ENGINEERING_TEST_NOT_ALLOWED")
        if task.operation == "create_commit" and not task.commit_message:
            raise CoreError("DEVELOPMENT_COMMIT_MESSAGE_REQUIRED")
        spec = workspace_contracts.TaskSpec(
            task_id="synthetic-engineering-preview",
            goal="Prepare " + task.operation,
            repo=str(self.workspace),
            allow_paths=list(self.allow_paths),
            deny_paths=list(workspace_contracts.HARD_DENY),
        )
        if workspace_contracts.check_boundaries(paths, spec):
            raise CoreError("BRIDGE_BOUNDARY_REJECTED")
        return {
            "capability": "engineering." + task.operation,
            "workspace_kind": "isolated_development",
            "bridge_task_spec": spec,
            "planned_test_argv": self.test_targets.get(task.test_id) if task.test_id is not None else None,
            "execution": "NOT_ENABLED",
            "core_authorization": "BLOCKED_UNKNOWN_CAPABILITY",
            "no_shell": True,
            "no_merge_deploy_push": True,
        }

    def execute(self, invocation: Invocation) -> None:
        raise CoreError("ENGINEERING_CAPABILITY_NOT_ENABLED")

    def verify(self, invocation: Invocation) -> None:
        raise CoreError("NO_ENGINEERING_EXECUTION_EVIDENCE")
