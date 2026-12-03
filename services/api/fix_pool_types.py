from pathlib import Path

ROOT = Path(__file__).resolve().parent / "app"


def update_file(path: Path) -> bool:
    original = path.read_text(encoding="utf-8")
    updated = original

    updated = updated.replace(
        "AsyncConnectionPool[dict[str, Any]]",
        "AsyncConnectionPool[AsyncConnection[DictRow]]",
    )
    updated = updated.replace(
        "AsyncConnectionPool[DictRow]",
        "AsyncConnectionPool[AsyncConnection[DictRow]]",
    )

    if updated != original:
        if "from psycopg import AsyncConnection" not in updated:
            if "from psycopg import " in updated:
                updated = updated.replace(
                    "from psycopg import ",
                    "from psycopg import AsyncConnection, ",
                    1,
                )
            else:
                updated = "from psycopg import AsyncConnection\n" + updated

        if "DictRow" in updated and "from psycopg.rows import DictRow" not in updated:
            updated = "from psycopg.rows import DictRow\n" + updated

        path.write_text(updated, encoding="utf-8")
        return True
    return False


def main() -> None:
    changed = 0
    for py_file in ROOT.rglob("*.py"):
        if update_file(py_file):
            print(f"Updated: {py_file}")
            changed += 1
    print(f"Total files updated: {changed}")


if __name__ == "__main__":
    main()