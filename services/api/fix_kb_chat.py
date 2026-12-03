from pathlib import Path

TARGET = Path(__file__).resolve().parent / "app" / "modules" / "kb_chat" / "service.py"


def main() -> None:
    lines = TARGET.read_text(encoding="utf-8").splitlines(keepends=True)
    fixed: list[str] = []
    changed = 0

    for line in lines:
        if line.strip() == "from psycopg import AsyncConnection" and not line.startswith("    "):
            fixed.append("    from psycopg import AsyncConnection\n")
            changed += 1
        else:
            fixed.append(line)

    TARGET.write_text("".join(fixed), encoding="utf-8")
    print(f"Fixed lines: {changed}")


if __name__ == "__main__":
    main()