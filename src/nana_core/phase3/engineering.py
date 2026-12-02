"""Compatibility imports for engineering preparation."""

from ..integration import workspace_contracts
from ..integration.preparation import EngineeringPreparationPort, EngineeringTask

__all__ = ["EngineeringPreparationPort", "EngineeringTask", "bridge_contracts"]


def bridge_contracts():
    return workspace_contracts
