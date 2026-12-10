from pathlib import Path 
import sqlite3
import numpy as np 
import pandas as pd 
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import ndcg_score, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# fixed seed so the model training is the same every run
SEED = 210

# awards to model, matching the tables built in candidates.py
AWARDS = ["MVP", "OPOY", "DPOY", "OROY", "DROY"]

# the model predicts vote share; judged on the real top 5
TARGET = "vote_share"
TOP_N = 5

# season totals that are divided by games played, due to change from16 to 17 regular season games 
COUNT_STATS = ["attempts", "completions", "pass_yards", "pass_tds", "interceptions_thrown", "sacks_taken",
               "carries", "rush_yards", "rush_tds", "targets", "receptions", "rec_yards", "rec_tds",
               "solo_tackles", "total_tackles", "tfl", "sacks", "qb_hits", "interceptions",
               "pass_breakups", "forced_fumbles", "total_epa"]

# stats that are already rates, so they don't need to be divided by games played
RATE_STATS = ["games", "years_exp", "epa_per_play", "third_down_epa", "q4_epa", "close_game_epa", "two_minute_epa"]

# raw position labels vary by season, group them as the position tables do
POSITION_GROUPS = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE",
                   "DE": "DL", "DT": "DL", "NT": "DL", "DL": "DL",
                   "LB": "LB", "OLB": "LB", "ILB": "LB", "MLB": "LB",
                   "CB": "DB", "DB": "DB", "S": "DB", "FS": "DB", "SAF": "DB"}

# one row per player, award, season and model; predicted ranks come from the model_rankings below
MODEL_RESULTS_SQL = """
DROP VIEW IF EXISTS model_rankings;
DROP TABLE IF EXISTS model_results;
CREATE TABLE model_results (
    player_id        TEXT NOT NULL REFERENCES players(player_id),
    season           INTEGER NOT NULL,
    award            TEXT NOT NULL,
    model            TEXT NOT NULL,
    split            TEXT,
    predicted_share  REAL,
    actual_share     REAL,
    actual_rank      INTEGER,
    PRIMARY KEY (player_id, season, award, model)
);
"""

# rank each model's predictions within a season and award, with the player's name for reading results
MODEL_RANKINGS_SQL = """
CREATE VIEW model_rankings AS
SELECT m.award, m.model, m.split, m.season, m.player_id, p.player_name, p.position,
       m.predicted_share, m.actual_share, m.actual_rank,
       RANK() OVER (PARTITION BY m.award, m.model, m.season ORDER BY m.predicted_share DESC) AS predicted_rank
FROM model_results m
JOIN players p ON p.player_id = m.player_id;
"""
# read one award's candidates with per-game stats computed in SQL, and the split each season belongs to
def load_candidates(conn, award):
    table = f"{award.lower()}_candidates"
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    per_game = [f"CAST(c.{s} AS REAL) / c.games AS {s}" for s in COUNT_STATS if s in columns]
    rates = [f"c.{s}" for s in RATE_STATS if s in columns]
    df = pd.read_sql(f"""
        SELECT c.player_id, c.season, c.position, s.split, c.{TARGET}, c.vote_rank,
               {", ".join(per_game + rates)}
        FROM {table} c
        JOIN (SELECT season, split FROM train_seasons
              UNION ALL SELECT season, split FROM validation_seasons
              UNION ALL SELECT season, split FROM test_seasons) s ON s.season = c.season
    """, conn)
    df["position_group"] = df["position"].map(POSITION_GROUPS).fillna("OTHER")
    return df
# turn candidates table into mofel inputs: numeric stats + one column per position group
def features(df, groups):
    X = df.drop(columns=["player_id", "season", "position", "position_group", "split", TARGET, "vote_rank"])
    dummies = pd.get_dummies(df["position_group"]).reindex(columns=groups, fill_value=0).astype(int)
    return pd.concat([X, dummies.add_prefix("pos_")], axis=1)

# each real top 5 player earns a score of (5 - |rank difference|) / 5 if in the predicted top 5
def top5_score(season_df, score_col):
    real = season_df.dropna(subset=["vote_rank"]).nsmallest(TOP_N, "vote_rank")
    predicted = season_df[score_col].rank(ascending = False, method = "first")
    points = [(TOP_N - abs(predicted[i] - row.vote_rank)) / TOP_N if predicted[i] <= TOP_N else 0
            for i, row in real.iterrows()]
    return float(np.mean(points)) if points else np.nan

# score each season in one split: top 5 score, Spearman, ndcg@5, and whether the top predicted player is correct
def evaluate(df, score_col):
    rows = []
    rows.extend(
        {
            "season": season,
            "top5_score": top5_score(season_df, score_col),
            "spearman": season_df.loc[season_df[TARGET] > 0, TARGET].corr(
                season_df.loc[season_df[TARGET] > 0, score_col], method="spearman"),
            "ndcg_at_5": ndcg_score(
                [season_df[TARGET].to_numpy()],
                [season_df[score_col].to_numpy()],
                k=TOP_N,
            ),
            "top1_correct": int(
                season_df.loc[season_df[score_col].idxmax(), "vote_rank"] == 1
            ),
        }
        for season, season_df in df.groupby("season")
    )
    return pd.DataFrame(rows)

# train each model on the train seasons, predict every season, save predictions and return a status dict fro main.py
def run():
    models = {
        "linear_regression": make_pipeline(
            SimpleImputer(strategy = "median"), 
            StandardScaler(), 
            LinearRegression() 
        ), 
        "random_forest": make_pipeline(
            SimpleImputer(strategy = "median"), 
            RandomForestRegressor(random_state = SEED, n_jobs = -1))
    }

    status = {"step": "train_models", "validation": {}, "test": {}}
    results = []

    with sqlite3.connect(DB_PATH) as conn:
        return predict(conn, models, status, results) 


# train each model for each aweard, predict every season, save predictions and return a status dict for main.py
def predict(conn, models, status, results):
    for award in AWARDS:
        df = load_candidates(conn, award)
        groups = sorted(df["position_group"].unique())
        X, y = features(df, groups), df[TARGET]
        train = df["split"] == "train"

        # baseline: rank by EPA per game (total_epa was divided by games above), with no learning
        df["baseline_epa"] = df["total_epa"]
        for name, model in models.items():
            model.fit(X[train], y[train])
            df[name] = model.predict(X)

        for name in ["baseline_epa", *models]:
            for split in ["validation", "test"]:
                part = df[df["split"] == split]
                scores = evaluate(part, name)
                line = (f"top5 {scores['top5_score'].mean():.2f}, ndcg@5 {scores['ndcg_at_5'].mean():.2f}, "
                        f"spearman {scores['spearman'].mean():.2f}, "
                        f"top1 {scores['top1_correct'].sum()}/{len(scores)}")
                # RMSE and R^2 compare predicted and real vote share over the whole split; the baseline
                # predicts EPA per game, not a share, so it only gets the ranking metrics
                if name != "baseline_epa":
                    rmse = mean_squared_error(part[TARGET], part[name]) ** 0.5
                    r2 = r2_score(part[TARGET], part[name])
                    line += f", rmse {rmse:.3f}, r2 {r2:.2f}"
                status[split][f"{award} {name}"] = line
            results.append(df.assign(award=award, model=name)[
                ["player_id", "season", "award", "model", "split", name, TARGET, "vote_rank"]
            ].rename(columns={name: "predicted_share", TARGET: "actual_share", "vote_rank": "actual_rank"}))
    # save every prediction, then rank them with a window function in the model_rankings view
    conn.executescript(MODEL_RESULTS_SQL)
    pd.concat(results).to_sql("model_results", conn, if_exists= "append", index = False)
    conn.executescript(MODEL_RANKINGS_SQL)
    status["predictions_saved"] = conn.execute("SELECT COUNT(*) FROM model_results").fetchone()[0]
    return status 
    
if __name__ == "__main__":
    result = run()
    for split in ("validation", "test"):
        print(f"{split}:")
        for key, line in result[split].items():
            print(f"  {key}: {line}")
    print(f"Saved {result['predictions_saved']} predictions to model_results")