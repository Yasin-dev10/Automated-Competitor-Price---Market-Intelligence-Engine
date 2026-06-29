from __future__ import annotations

from pathlib import Path

from scraper.storage import get_connection


def main() -> None:
    migration_dir = Path("db/migrations")
    migration_files = sorted(migration_dir.glob("*.sql"))
    if not migration_files:
        print("No migrations found.")
        return

    with get_connection() as conn:
        with conn.cursor() as cur:
            for migration in migration_files:
                cur.execute(migration.read_text(encoding="utf-8"))
                print(f"Applied {migration}")
        conn.commit()


if __name__ == "__main__":
    main()

