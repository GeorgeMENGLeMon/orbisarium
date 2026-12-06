from __future__ import annotations

from pathlib import Path

from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.sources.profiles import ProfileService
from getinfo.sources.registry import SourceUniverseRepository


class _Context:
    def __init__(self, owner: "_FakePostgresConnection") -> None:
        self.owner = owner

    def __enter__(self) -> None:
        self.owner.transaction_entries += 1

    def __exit__(self, exc_type, exc, traceback) -> bool:
        self.owner.transaction_exits += 1
        return False


class _Cursor:
    def __enter__(self) -> "_Cursor":
        return self

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


class _FakePostgresConnection:
    def __init__(self) -> None:
        self.transaction_entries = 0
        self.transaction_exits = 0
        self.commit_calls = 0
        self.rollback_calls = 0

    def transaction(self) -> _Context:
        return _Context(self)

    def cursor(self) -> _Cursor:
        return _Cursor()

    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1


def test_postgres_repositories_use_nested_transaction_contexts(
    tmp_path: Path,
) -> None:
    for repository in (
        SourceUniverseRepository(_FakePostgresConnection(), dialect="postgres"),
        ProfileService(_FakePostgresConnection(), dialect="postgres"),
        SourceDocumentRepository(
            _FakePostgresConnection(),
            dialect="postgres",
            object_root=tmp_path / "objects",
        ),
    ):
        connection = repository.connection

        with repository._transaction():
            pass

        assert connection.transaction_entries == 1
        assert connection.transaction_exits == 1
        assert connection.commit_calls == 0
        assert connection.rollback_calls == 0
