from pathlib import Path

ROOT = Path(__file__).resolve().parent / "app"


def _ensure_import(content: str, import_line: str) -> str:
    if import_line in content:
        return content
    lines = content.splitlines(keepends=True)
    insert_idx = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("from ") or stripped.startswith("import "):
            insert_idx = i + 1
    lines.insert(insert_idx, import_line + "\n")
    return "".join(lines)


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
        updated = _ensure_import(updated, "from psycopg import AsyncConnection")
        updated = _ensure_import(updated, "from psycopg.rows import DictRow")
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