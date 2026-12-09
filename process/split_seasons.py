from pathlib import Path
import random
import sqlite3
import pandas as pd

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# fixed seed so the split is the same every run
SEED = 210

# seasons with one vote per voter, and seasons with ranked ballots (from 2022)
SINGLE_VOTE_SEASONS = list(range(2012, 2022))
RANKED_SEASONS = list(range(2022, 2026))


# split the seasons into train, validation and test, save them to the database and return a status dict for main.py
def run():
    # train gets 5 single-vote and 2 ranked seasons; the held-out seasons are split between test and validation
    rng = random.Random(SEED)
    train = rng.sample(SINGLE_VOTE_SEASONS, 5) + rng.sample(RANKED_SEASONS, 2)
    held_out = sorted(s for s in SINGLE_VOTE_SEASONS + RANKED_SEASONS if s not in train)
    test = rng.sample(held_out, 3)
    validation = [s for s in held_out if s not in test]

    assert len(train) + len(validation) + len(test) == len(SINGLE_VOTE_SEASONS + RANKED_SEASONS)

    # save each split as its own table of seasons
    splits = {"train": train, "validation": validation, "test": test}
    with sqlite3.connect(DB_PATH) as conn:
        for name, seasons in splits.items():
            table = pd.DataFrame({"season": seasons, "split": name})
            table.to_sql(f"{name}_seasons", conn, if_exists="replace", index=False)

    return {"step": "split_seasons", **{name: sorted(seasons) for name, seasons in splits.items()}}


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    for name in ("train", "validation", "test"):
        print(f"{name}: {result[name]}")