"""One local Orbisarium project ledger, not provider/account billing telemetry."""
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import stat


LIMIT_MICRO_USD = 50_000_000


class BudgetUnavailable(Exception):
    pass


def project_ledger_path():
    # --public-copy rewrites HOME. The OS account directory is independent of it.
    import pwd
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    return home / "Library/Application Support/Orbisarium/Budgets/project.sqlite"


def initialize_project_budget(*, reconciled_prior_micro_usd: int):
    """Trusted one-time action; include ALL past/out-of-band costs, rounded UP."""
    if type(reconciled_prior_micro_usd) is not int or not 0 <= reconciled_prior_micro_usd <= LIMIT_MICRO_USD:
        raise ValueError("A reconciled project opening balance in micro-USD is required")
    path = project_ledger_path()
    if path != path.resolve():
        raise BudgetUnavailable
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Never open an existing ledger for initialization, even one with a failed migration.
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE budget (
            id INTEGER PRIMARY KEY CHECK(id=1), committed INTEGER NOT NULL CHECK(committed>=0),
            pending INTEGER NOT NULL CHECK(pending IN (0,1))) STRICT""")
        db.execute("INSERT INTO budget VALUES (1,?,0)", (reconciled_prior_micro_usd,))


def _connect():
    path = project_ledger_path()
    info = path.lstat()
    if (path != path.resolve() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise BudgetUnavailable
    return sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)


def _update(statement, params=()):
    try:
        with closing(_connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(statement, params).rowcount != 1:
                raise BudgetUnavailable
    except (OSError, sqlite3.Error) as exc:
        raise BudgetUnavailable from exc


def reserve(amount):
    if type(amount) is not int or not 0 < amount <= LIMIT_MICRO_USD:
        raise BudgetUnavailable
    _update("""UPDATE budget SET committed=committed+?, pending=1
               WHERE id=1 AND pending=0 AND committed BETWEEN 0 AND ?""",
            (amount, LIMIT_MICRO_USD - amount))


def confirm_usage():
    # Never refund from model-reported counts. A crash or uncertain charge leaves
    # the project closed, including other processes, until operator reconciliation.
    _update("UPDATE budget SET pending=0 WHERE id=1 AND pending=1")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=initialize_project_budget.__doc__)
    parser.add_argument("--reconciled-prior-micro-usd", required=True, type=int)
    args = parser.parse_args()
    try:
        initialize_project_budget(reconciled_prior_micro_usd=args.reconciled_prior_micro_usd)
    except FileExistsError:
        parser.exit(1, "An existing project ledger cannot be reinitialized.\n")
