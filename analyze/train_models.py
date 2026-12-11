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

# season totals that are divided by games played, due to change from 16 to 17 regular season games 
COUNT_STATS = ["attempts", "completions", "pass_yards", "pass_tds", "interceptions_thrown", "sacks_taken",
               "carries", "rush_yards", "rush_tds", "targets", "receptions", "rec_yards", "rec_tds",
               "solo_tackles", "total_tackles", "tfl", "sacks", "qb_hits", "interceptions",
               "pass_breakups", "forced_fumbles", "total_epa"]

# stats that are already rates, so they don't need to be divided by games played
RATE_STATS = ["games", "years_exp", "epa_per_play", "third_down_epa", "q4_epa", "close_game_epa", "two_minute_epa"]

# defensive awards are judged on drive-stop rate instead of EPA: a defender only gets EPA on plays he is
# credited on, so EPA measures defense poorly; drive-stop rate asks whether the drives he played on ended without points
DEFENSIVE_AWARDS = {"DPOY", "DROY"}
EPA_STATS = {"total_epa", "epa_per_play", "third_down_epa", "q4_epa", "close_game_epa", "two_minute_epa"}

# raw position labels vary by season, so group them as the position tables do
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
# each season's real winner next to each leave-one-season-out model's #1 pick; a season is a "strong correction"
# when both models pick someone other than the winner, and "split" when only one does
AWARD_VERDICTS_SQL = """
DROP VIEW IF EXISTS award_verdicts;
CREATE VIEW award_verdicts AS
WITH winners AS (
    SELECT DISTINCT award, season, player_id AS winner_id, player_name AS actual_winner
    FROM model_rankings
    WHERE actual_rank = 1
),
picks AS (
    SELECT award, season,
           MAX(CASE WHEN model = 'linear_regression_loso' THEN player_id END)   AS lr_id,
           MAX(CASE WHEN model = 'linear_regression_loso' THEN player_name END) AS lr_pick,
           MAX(CASE WHEN model = 'random_forest_loso'     THEN player_id END)   AS rf_id,
           MAX(CASE WHEN model = 'random_forest_loso'     THEN player_name END) AS rf_pick
    FROM model_rankings
    WHERE predicted_rank = 1 AND model LIKE '%_loso'
    GROUP BY award, season
)
SELECT w.award, w.season, w.actual_winner, p.lr_pick, p.rf_pick,
       CASE WHEN p.lr_id = w.winner_id AND p.rf_id = w.winner_id THEN 'agree'
            WHEN p.lr_id <> w.winner_id AND p.rf_id <> w.winner_id THEN 'strong correction'
            ELSE 'split'
       END AS verdict
FROM winners w
JOIN picks p ON p.award = w.award AND p.season = w.season;
"""


# read one award's candidates with per-game stats computed in SQL, and the split each season belongs to
def load_candidates(conn, award):
    table = f"{award.lower()}_candidates"
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    defensive = award in DEFENSIVE_AWARDS
    per_game = [f"CAST(c.{s} AS REAL) / c.games AS {s}" for s in COUNT_STATS
                if s in columns and not (defensive and s in EPA_STATS)]
    rates = [f"c.{s}" for s in RATE_STATS if s in columns and not (defensive and s in EPA_STATS)]
    # defensive awards replace the EPA columns with drive-stop rate from def_drive_stops
    stops = (", d.drive_stop_rate", "LEFT JOIN def_drive_stops d ON d.player_id = c.player_id AND d.season = c.season") \
        if defensive else ("", "")
    df = pd.read_sql(f"""
        SELECT c.player_id, c.season, c.position, s.split, c.{TARGET}, c.vote_rank,
               {", ".join(per_game + rates)}{stops[0]}
        FROM {table} c
        {stops[1]}
        JOIN (SELECT season, split FROM train_seasons
              UNION ALL SELECT season, split FROM validation_seasons
              UNION ALL SELECT season, split FROM test_seasons) s ON s.season = c.season
    """, conn)
    df["position_group"] = df["position"].map(POSITION_GROUPS).fillna("OTHER")
    return df


# turn candidates table into model inputs: numeric stats + one column per position group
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
# the two models compared against the baseline
def build_models():
    return {
        "linear_regression": make_pipeline(
            SimpleImputer(strategy = "median"),
            StandardScaler(),
            LinearRegression()
        ),
        "random_forest": make_pipeline(
            SimpleImputer(strategy = "median"),
            RandomForestRegressor(random_state = SEED, n_jobs = -1))
    }


# one status line of ranking metrics for a set of seasons
def metrics_line(scores):
    return (f"top5 {scores['top5_score'].mean():.2f}, ndcg@5 {scores['ndcg_at_5'].mean():.2f}, "
            f"spearman {scores['spearman'].mean():.2f}, "
            f"top1 {scores['top1_correct'].sum()}/{len(scores)}")


# the columns saved to model_results for one model's predictions
def to_results(df, award, name):
    return df.assign(award=award, model=name)[
        ["player_id", "season", "award", "model", "split", name, TARGET, "vote_rank"]
    ].rename(columns={name: "predicted_share", TARGET: "actual_share", "vote_rank": "actual_rank"})


# train each model on the train seasons and add its predictions for every row as a column named after it
def fit_on_train(df, X, y, models):
    train = df["split"] == "train"
    for name, model in models.items():
        model.fit(X[train], y[train])
        df[name] = model.predict(X)


# leave-one-season-out: for each season, train on the other 13 and predict it, so every season
# gets a prediction from a model that never saw it; adds a <name>_loso column and returns its status lines
def leave_one_season_out(df, X, y, models, award):
    lines = {}
    for name, model in models.items():
        loso = f"{name}_loso"
        df[loso] = np.nan
        for season in sorted(df["season"].unique()):
            held_out = df["season"] == season
            model.fit(X[~held_out], y[~held_out])
            df.loc[held_out, loso] = model.predict(X[held_out])
        lines[f"{award} {name}"] = metrics_line(evaluate(df, loso))
    return lines


# score each model on the validation and test seasons and return {split: {award model: status line}}
def score_splits(df, names, award):
    lines = {"validation": {}, "test": {}}
    for name in names:
        for split in lines:
            part = df[df["split"] == split]
            line = metrics_line(evaluate(part, name))
            # RMSE and R^2 compare predicted and real vote share over the whole split; the baseline
            # predicts EPA per game or drive-stop rate, not a share, so it only gets the ranking metrics
            if name != "baseline":
                rmse = mean_squared_error(part[TARGET], part[name]) ** 0.5
                r2 = r2_score(part[TARGET], part[name])
                line += f", rmse {rmse:.3f}, r2 {r2:.2f}"
            lines[split][f"{award} {name}"] = line
    return lines


# save every prediction, rank them with a window function in model_rankings, build award_verdicts,
# and return one summary line per award
def save_results(conn, results):
    conn.executescript(MODEL_RESULTS_SQL)
    pd.concat(results).to_sql("model_results", conn, if_exists= "append", index = False)
    conn.executescript(MODEL_RANKINGS_SQL)
    conn.executescript(AWARD_VERDICTS_SQL)
    summary = {}
    verdicts = pd.read_sql("SELECT * FROM award_verdicts ORDER BY award, season", conn)
    for award, rows in verdicts.groupby("award", sort=False):
        counts = rows["verdict"].value_counts()
        strong = rows[rows["verdict"] == "strong correction"]
        summary[award] = (
            f"agree {counts.get('agree', 0)}/{len(rows)}, split {counts.get('split', 0)}, "
            f"strong corrections {counts.get('strong correction', 0)}"
            + "".join(f"; {r.season}: {r.actual_winner} won, models picked {r.lr_pick} / {r.rf_pick}"
                      for r in strong.itertuples()))
    return summary


# train, cross-validate and score every model for every award, save the predictions,
# and return a status dict for main.py
def train_and_score(conn, models):
    status = {"step": "train_models", "validation": {}, "test": {}, "leave_one_season_out": {}, "verdicts": {}}
    results = []
    for award in AWARDS:
        df = load_candidates(conn, award)
        groups = sorted(df["position_group"].unique())
        X, y = features(df, groups), df[TARGET]

        # baseline, with no learning: EPA per game on offense (total_epa was divided by games above),
        # drive-stop rate on defense
        df["baseline"] = df["drive_stop_rate"] if award in DEFENSIVE_AWARDS else df["total_epa"]
        fit_on_train(df, X, y, models)
        status["leave_one_season_out"].update(leave_one_season_out(df, X, y, models, award))
        results += [to_results(df, award, f"{name}_loso") for name in models]

        names = ["baseline", *models]
        for split, lines in score_splits(df, names, award).items():
            status[split].update(lines)
        results += [to_results(df, award, name) for name in names]

    status["verdicts"] = save_results(conn, results)
    status["predictions_saved"] = conn.execute("SELECT COUNT(*) FROM model_results").fetchone()[0]
    return status


# run every model and return a status dict for main.py
def run():
    with sqlite3.connect(DB_PATH) as conn:
        return train_and_score(conn, build_models())


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    for split in ("validation", "test", "leave_one_season_out", "verdicts"):
        print(f"{split}:")
        for key, line in result[split].items():
            print(f"  {key}: {line}")
    print(f"Saved {result['predictions_saved']} predictions to model_results")