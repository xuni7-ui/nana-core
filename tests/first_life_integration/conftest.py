"""Explicit branch fixture for isolated developer-only preflight unit tests.

These tests use fresh synthetic homes and observe the exact checkout state,
including detached HEAD in CI. The test's expected value is independent of
the production tool's original branch pin and never authorizes dispatch.
"""

import subprocess

import pytest

from tools.nana_first_life_integration import dev


@pytest.fixture
def approved_dev_branch(monkeypatch):
    branch = subprocess.check_output(
        ["git", "branch", "--show-current"], cwd=dev.REPO, text=True
    ).strip()
    monkeypatch.setattr(dev, "BRANCH", branch)
    return branch
