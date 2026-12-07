import random
import pandas as pd 
from pathlib import Path 
import sqlite3
SEED = 210
single = list(range(2012, 2022))
ranked = list(range(2022, 2026))

rng = random.Random(SEED)
train = rng.sample(single, 5) + rng.sample(ranked, 2)
held_out = sorted(s for s in single + ranked if s not in train)
test = rng.sample(held_out, 3)
validation = [s for s in held_out if s not in test] 

assert len(train) + len(validation) + len(test) == 14

train = pd.DataFrame({"season": train, "split": "train"})
test = pd.DataFrame({"season": test, "split": "test"})
validation = pd.DataFrame({"season": validation, "split": "validation"})

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

with sqlite3.connect(DB_PATH) as conn:        
    train.to_sql("train_seasons", conn, if_exists="replace", index=False)
    test.to_sql("test_seasons", conn, if_exists="replace", index=False)
    validation.to_sql("validation_seasons", conn, if_exists="replace", index=False)
    print(pd.read_sql("SELECT * FROM train_seasons", conn))
    print(pd.read_sql("SELECT * FROM test_seasons", conn))
    print(pd.read_sql("SELECT * FROM validation_seasons", conn))