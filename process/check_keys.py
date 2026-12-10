from pathlib import Path
import sqlite3

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"


# check the keys declared in each CREATE TABLE and return a status dict for main.py
# primary keys are enforced as each table is filled; foreign keys are checked here, once every table exists,
# because the pipeline rebuilds parent tables (like players) after some of their child tables
def run():
    status = {"step": "check_keys", "warnings": {"foreign key violations": []}}

    with sqlite3.connect(DB_PATH) as conn:
        tables = [name for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]

        # count the tables with a primary key and the foreign keys declared across the database
        keyed = [t for t in tables if any(col[5] for col in conn.execute(f"PRAGMA table_info({t})"))]
        foreign_keys = sum(len(conn.execute(f"PRAGMA foreign_key_list({t})").fetchall()) for t in tables)

        # every non-empty foreign key must match a row in its parent table
        counts = {}
        for table, _, parent, _ in conn.execute("PRAGMA foreign_key_check"):
            counts[(table, parent)] = counts.get((table, parent), 0) + 1
        for (table, parent), n in counts.items():
            status["warnings"]["foreign key violations"].append(f"{table}: {n} rows with no match in {parent}")

    status["tables_with_primary_keys"] = len(keyed)
    status["foreign_keys"] = foreign_keys
    status["staging_tables_without_keys"] = sorted(set(tables) - set(keyed))
    return status


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"{result['tables_with_primary_keys']} tables with primary keys, {result['foreign_keys']} foreign keys")
    print(f"Staging tables without keys: {', '.join(result['staging_tables_without_keys'])}")
    for line in result["warnings"]["foreign key violations"]:
        print(f"  {line}")