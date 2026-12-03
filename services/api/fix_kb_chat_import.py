from pathlib import Path

TARGET = Path(__file__).resolve().parent / "app" / "modules" / "kb_chat" / "service.py"


def main() -> None:
    text = TARGET.read_text(encoding="utf-8")
    if "from psycopg import AsyncConnection" not in text:
        if "from psycopg import " in text:
            text = text.replace(
                "from psycopg import ",
                "from psycopg import AsyncConnection, ",
                1,
            )
        else:
            lines = text.splitlines(keepends=True)
            insert_idx = 0
            for i, line in enumerate(lines):
                stripped = line.strip()
                if stripped.startswith("from ") or stripped.startswith("import "):
                    insert_idx = i + 1
            lines.insert(insert_idx, "from psycopg import AsyncConnection\n")
            text = "".join(lines)

    TARGET.write_text(text, encoding="utf-8")
    print("Ensured AsyncConnection import in kb_chat/service.py")


if __name__ == "__main__":
    main()