from __future__ import annotations


class _ProductionCapability:
    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return f"<sealed Paper Atlas capability: {self._name}>"


_TASK23_EXECUTION_CAPABILITY = _ProductionCapability("task23-execution")
_COORDINATOR_CONSTRUCTION_CAPABILITY = _ProductionCapability(
    "coordinator-construction"
)


def _task23_execution_capability() -> object:
    return _TASK23_EXECUTION_CAPABILITY


def require_task23_execution_capability(value: object) -> None:
    if value is not _TASK23_EXECUTION_CAPABILITY:
        raise PermissionError(
            "Task 2/3 execution journal is restricted to the production executor"
        )


def _coordinator_construction_capability() -> object:
    return _COORDINATOR_CONSTRUCTION_CAPABILITY


def require_coordinator_construction_capability(value: object) -> None:
    if value is not _COORDINATOR_CONSTRUCTION_CAPABILITY:
        raise PermissionError(
            "Paper Atlas coordinator construction is restricted to the "
            "production builder"
        )


__all__ = [
    "require_coordinator_construction_capability",
    "require_task23_execution_capability",
]
