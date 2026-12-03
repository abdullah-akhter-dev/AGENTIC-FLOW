from pathlib import Path

TARGET = Path(__file__).resolve().parent / "app" / "workers" / "kb_autodraft.py"


def main() -> None:
    lines = TARGET.read_text(encoding="utf-8").splitlines(keepends=True)
    filtered = [
        line for line in lines if line.strip() != "from psycopg import AsyncConnection"
    ]
    text = "".join(filtered)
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
    print("Fixed kb_autodraft.py")


if __name__ == "__main__":
    main()