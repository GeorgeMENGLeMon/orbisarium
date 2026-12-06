# Frozen Legacy Repository Fixtures

These two files preserve the project's historical Paper Atlas repository
implementations for migration and tamper-detection tests:

- `legacy_repository_dd178ad.py`: source commit
  `dd178adaab02825f95a08e9bfee418f9ed3cb373`.
- `legacy_repository_279b499.py`: source commit
  `279b49998dc5723f58f9bd60d9807570ffe1deff`.

Both originate from `src/getinfo/paper_atlas/repository.py` in the original local
project. Trailing blank lines are normalized. Tests verify the SHA-256 of each
fixture before loading it. They are not production implementations and must not
be updated to match current behavior.

Using frozen fixtures keeps migration checks executable in source-only exports,
shallow clones, and the recovery repository without publishing the old Git
history or depending on an external checkout.
