"""
Vacuum every .s3db file in root/db.

Usage (from the Office Assistant folder):
    python specs\vacuum_all.py

Notes:
- Uses the Python standard library only (sqlite3 is built in).
- Skips any file that is currently locked (another process has it open).
- Reports per-file before/after size and a final total.
- VACUUM rebuilds the file in-place; SQLite needs free disk space roughly
  equal to the largest database while the operation runs.
"""

import os
import sqlite3
import sys
from pathlib import Path

# Resolve db folder relative to this script (specs/ -> ../root/db)
SCRIPT_DIR = Path(__file__).resolve().parent
DB_DIR = (SCRIPT_DIR.parent / "root" / "db").resolve()


def human(n_bytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n_bytes < 1024:
            return f"{n_bytes:,.1f} {unit}"
        n_bytes /= 1024
    return f"{n_bytes:,.1f} TB"


def vacuum_one(path: Path) -> tuple[int, int, str | None]:
    """Vacuum one DB. Returns (size_before, size_after, error_or_None)."""
    size_before = path.stat().st_size
    try:
        # isolation_level=None puts sqlite3 in autocommit mode, which
        # is required because VACUUM cannot run inside a transaction.
        conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
        try:
            conn.execute("VACUUM;")
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        return size_before, size_before, str(exc)
    except Exception as exc:  # pragma: no cover
        return size_before, size_before, f"{type(exc).__name__}: {exc}"
    return size_before, path.stat().st_size, None


def main() -> int:
    if not DB_DIR.is_dir():
        print(f"db folder not found at {DB_DIR}", file=sys.stderr)
        return 2

    files = sorted(DB_DIR.glob("*.s3db"))
    if not files:
        print(f"no .s3db files found in {DB_DIR}", file=sys.stderr)
        return 1

    print(f"Vacuuming {len(files)} database(s) in {DB_DIR}\n")
    print(f"{'name':<30} {'before':>12} {'after':>12} {'reclaimed':>12}  status")
    print("-" * 86)

    total_before = 0
    total_after = 0
    failures: list[tuple[str, str]] = []

    for path in files:
        before, after, err = vacuum_one(path)
        total_before += before
        total_after += after
        if err is None:
            reclaimed = before - after
            status = "ok" if reclaimed >= 0 else "grew"
            print(f"{path.name:<30} {human(before):>12} {human(after):>12} "
                  f"{human(reclaimed):>12}  {status}")
        else:
            failures.append((path.name, err))
            print(f"{path.name:<30} {human(before):>12} {'-':>12} "
                  f"{'-':>12}  FAIL: {err}")

    print("-" * 86)
    reclaimed_total = total_before - total_after
    pct = (reclaimed_total / total_before * 100) if total_before else 0
    print(f"{'TOTAL':<30} {human(total_before):>12} {human(total_after):>12} "
          f"{human(reclaimed_total):>12}  ({pct:.1f}%)")

    if failures:
        print(f"\n{len(failures)} file(s) failed:")
        for name, err in failures:
            print(f"  - {name}: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
