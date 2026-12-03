from pathlib import Path

TARGET = Path(__file__).resolve().parent / "app" / "modules" / "kb_chat" / "service.py"


def main() -> None:
    text = TARGET.read_text(encoding="utf-8")
    text = text.replace(
        "from app.core.config importSettings",
        "from app.core.config import Settings",
    )
    text = text.replace(
        "from psycopg import Error as PsycopgError\n",
        "from psycopg import AsyncConnection, Error as PsycopgError\n",
        1,
    )
    TARGET.write_text(text, encoding="utf-8")
    print("Fixed top imports in kb_chat/service.py")


if __name__ == "__main__":
    main()