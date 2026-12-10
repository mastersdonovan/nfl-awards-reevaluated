from pathlib import Path
import random
import sqlite3
import pandas as pd

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# fixed seed so the split is the same every run
SEED = 210

# divide seasons into unique eras, based on significant rule changes and the introduction of ranked ballots for awards
ERAS = {
    "2012-2017": list(range(2012, 2018)),
    "2018-2021": list(range(2018, 2022)), 
    "2022-2025": list(range(2022, 2026)),
}
TEST_PER_ERA = 1 
VALIDATION_PER_ERA = 1

# one table of seasons per split
SPLIT_TABLE_SQL = """
DROP TABLE IF EXISTS {name}_seasons;
CREATE TABLE {name}_seasons (
    season  INTEGER NOT NULL,
    split   TEXT,
    PRIMARY KEY (season)
);
"""


# split the seasons into train, validation and test, balanced across eras 
def run():
    rng = random.Random(SEED)
    splits = {"train": [], "validation": [], "test": []}
    for seasons in ERAS.values():
        #shuffle a copy so ERAS doesn't get modified
        shuffled = rng.sample(seasons, len(seasons))
        splits["test"] +=  shuffled[:TEST_PER_ERA]
        splits["validation"] += shuffled[TEST_PER_ERA:TEST_PER_ERA + VALIDATION_PER_ERA]
        splits["train"] += shuffled[TEST_PER_ERA + VALIDATION_PER_ERA:] 
    all_seasons = [s for seasons in ERAS.values() for s in seasons]
    assert sorted(sum(splits.values(), [])) == sorted(all_seasons), "split seasons do not cover every season exactly once"
    # save each split as its own table of seasons
    with sqlite3.connect(DB_PATH) as conn:
        for name, seasons in splits.items():
            table = pd.DataFrame({"season": seasons, "split": name})
            conn.executescript(SPLIT_TABLE_SQL.format(name=name))
            table.to_sql(f"{name}_seasons", conn, if_exists="append", index=False)
            
    return {"step": "split_seasons", **{name: sorted(seasons) for name, seasons in splits.items()}} 


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    for name in ("train", "validation", "test"):
        print(f"{name}: {result[name]}")