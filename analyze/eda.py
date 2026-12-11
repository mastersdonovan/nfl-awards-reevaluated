from pathlib import Path
import sqlite3
import matplotlib
matplotlib.use("Agg")  # draw to files, not a window, so main.py never pauses
import matplotlib.pyplot as plt
import pandas as pd

# train_models lives next to this file: import it as a package from main.py, or directly when run on its own
try:
    from analyze.train_models import AWARDS, SEED, TARGET, POSITION_GROUPS, DEFENSIVE_AWARDS, load_candidates, features
except ImportError:
    from train_models import AWARDS, SEED, TARGET, POSITION_GROUPS, DEFENSIVE_AWARDS, load_candidates, features
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# folder for saved figures, next to data/
FIGURES_DIR = Path(__file__).resolve().parents[1] / "figures"

# one fixed color per position group, in the same order on every figure (checked for colorblind separation)
POSITION_COLORS = {"QB": "#257de0", "RB": "#f47230", "WR": "#00b894", "TE": "#f2a600",
                   "DL": "#ee7fac", "LB": "#008a17", "DB": "#6a4ce2"}
DEFENSE = {"DL", "LB", "DB"}

# how many non-vote-getters per season to show on the vote share plot, ranked by EPA per game
TOP_FIELD = 50

# readable names for model features on the importance chart
FEATURE_LABELS = {"total_epa": "EPA per game", "epa_per_play": "EPA per play", "third_down_epa": "3rd-down EPA",
                  "q4_epa": "4th-quarter EPA", "close_game_epa": "Close-game EPA", "two_minute_epa": "2-minute EPA",
                  "drive_stop_rate": "Drive-stop rate", "games": "Games", "years_exp": "Years of experience", "qb_hits": "QB hits", "tfl": "Tackles for loss",
                  "pass_tds": "Pass TDs", "rush_tds": "Rush TDs", "rec_tds": "Receiving TDs", "rec_yards": "Receiving yards",
                  "interceptions_thrown": "Interceptions thrown", "sacks_taken": "Sacks taken"}


# save a figure to FIGURES_DIR and return its file name
def save(fig, name):
    path = FIGURES_DIR / name
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path.name


# league average EPA per play by season for passes and runs, with lines where the later eras start
def league_epa_by_season(conn):
    df = pd.read_sql("""
    SELECT season, play_type, AVG(epa) AS avg_epa
    FROM reg_plays
    GROUP BY season, play_type
    """, conn)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for play_type, rows in df.groupby("play_type"):
        ax.plot(rows["season"], rows["avg_epa"], marker="o", label=play_type.capitalize())

    # EPA of 0 means an average play
    ax.axhline(0, color="black", linewidth=0.8)

    # dashed lines where era 2 and era 3 begin
    for era_start, label in ((2018, "Era 2"), (2022, "Era 3")):
        ax.axvline(x=era_start - 0.5, color="gray", linestyle="dashed")
        ax.text(era_start - 0.4, ax.get_ylim()[1] - 0.01, label, rotation=90, color="gray", va="top")

    ax.set_title("League Average EPA per Play by Season")
    ax.set_xlabel("Season")
    ax.set_ylabel("EPA per play")
    ax.legend()
    return save(fig, "fig1_league_epa_by_season.png")


# MVP vote share against EPA per game, colored by position group, for vote-getters and the top of the field
def mvp_share_vs_epa(conn):
    df = pd.read_sql("""
    WITH ranked AS (
        SELECT c.player_id, c.season, p.player_name, c.position, c.vote_share, c.vote_rank,
               c.total_epa * 1.0 / c.games AS epa_per_game,
               ROW_NUMBER() OVER (PARTITION BY c.season ORDER BY c.total_epa * 1.0 / c.games DESC) AS field_rank
        FROM mvp_candidates c
        JOIN players p ON p.player_id = c.player_id
    )
    SELECT * FROM ranked
    WHERE vote_share > 0 OR field_rank <= ?
    """, conn, params=(TOP_FIELD,))
    df["group"] = df["position"].map(POSITION_GROUPS)

    fig, ax = plt.subplots(figsize=(8, 5))
    for group, color in POSITION_COLORS.items():
        rows = df[df["group"] == group]
        if rows.empty:
            continue
        marker = "^" if group in DEFENSE else "o"
        ax.scatter(rows["epa_per_game"], rows["vote_share"], s=28, color=color, marker=marker,
                   edgecolor="#333333", linewidth=0.4, alpha=0.85, label=group)

    ax.axvline(0, color="black", linewidth=0.8)
    ax.set_title(f"MVP Vote Share vs. EPA per Game, 2012–2025 (vote-getters and top {TOP_FIELD} per season)")
    ax.set_xlabel("EPA per game (defenders: flipped offensive EPA on plays they were credited on)")
    ax.set_ylabel("MVP vote share")
    ax.legend(title="Position", ncol=2, fontsize=8)
    return save(fig, "fig2_mvp_share_vs_epa.png")


# EPA per game for the field, vote-getters who didn't win, and winners, one panel per award
def winners_vs_field(conn):
    fig, axes = plt.subplots(1, len(AWARDS), figsize=(13, 4), sharey=False)
    for ax, award in zip(axes, AWARDS):
        # defensive awards are judged on drive-stop rate instead of EPA (see train_models.py)
        defensive = award in DEFENSIVE_AWARDS
        metric = "d.drive_stop_rate" if defensive else "c.total_epa * 1.0 / c.games"
        join = "LEFT JOIN def_drive_stops d ON d.player_id = c.player_id AND d.season = c.season" if defensive else ""
        df = pd.read_sql(f"""
        SELECT {metric} AS epa_per_game,
               CASE WHEN c.won = 1 THEN 'Winners'
                    WHEN c.vote_share > 0 THEN 'Other vote-getters'
                    ELSE 'No votes' END AS outcome
        FROM {award.lower()}_candidates c
        {join}
        """, conn)
        order = ["No votes", "Other vote-getters", "Winners"]
        groups = [df.loc[df["outcome"] == o, "epa_per_game"].dropna() for o in order]
        ax.boxplot(groups, showfliers=False, widths=0.5, medianprops={"color": "#257de0", "linewidth": 2})
        # every winner as a dot, since there are only 14
        winners = groups[2]
        ax.scatter([3] * len(winners), winners, s=14, color="#f47230", edgecolor="#333333", linewidth=0.4, zorder=3)
        ax.set_xticks([1, 2, 3], ["No\nvotes", "Other\nvote-getters", "Winners"], fontsize=8)
        ax.set_title(award)
        ax.set_ylabel("Drive-stop rate" if defensive else ("EPA per game" if award == AWARDS[0] else ""))
        if not defensive:
            ax.axhline(0, color="black", linewidth=0.6)
    fig.suptitle("EPA per Game (offense) and Drive-Stop Rate (defense) by Voting Outcome, 2012–2025 (boxes: middle 50%; dots: each winner)")
    fig.tight_layout()
    return save(fig, "fig3_winners_vs_field.png")


# top 8 random forest feature importances for each award, from the same model and seed as train_models.py
def feature_importance(conn):
    fig, axes = plt.subplots(1, len(AWARDS), figsize=(15, 4.5))
    for ax, award in zip(axes, AWARDS):
        df = load_candidates(conn, award)
        groups = sorted(df["position_group"].unique())
        X, y = features(df, groups), df[TARGET]
        train = df["split"] == "train"
        model = make_pipeline(SimpleImputer(strategy="median"), RandomForestRegressor(random_state=SEED, n_jobs=-1))
        model.fit(X[train], y[train])

        importances = pd.Series(model[-1].feature_importances_, index=X.columns).nlargest(8).iloc[::-1]
        labels = [FEATURE_LABELS.get(f, f.replace("pos_", "Position: ").replace("_", " ").capitalize())
                  for f in importances.index]
        ax.barh(labels, importances.values, color="#257de0", height=0.6)
        ax.set_title(award)
        ax.tick_params(axis="y", labelsize=8)
        ax.set_xlabel("Importance")
    fig.suptitle("Random Forest Feature Importance by Award (top 8; counting stats are per game; trained on the 8 training seasons)")
    fig.tight_layout()
    return save(fig, "fig4_feature_importance.png")


# save every figure and return a status dict for main.py
def run():
    FIGURES_DIR.mkdir(exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        figures = [league_epa_by_season(conn), mvp_share_vs_epa(conn),
                   winners_vs_field(conn), feature_importance(conn)]
    return {"step": "eda", "figures": figures}


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"Saved figures: {', '.join(result['figures'])}")