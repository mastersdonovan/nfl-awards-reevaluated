from pathlib import Path
import sqlite3
import nflreadpy as nrp

# establish the path to the database file
SEASONS = list(range(2012, 2026))
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# define the columns to extract from the play-by-play data
PBP_COLUMNS = [
    "season", "season_type", "week", "game_id", "play_id", "posteam", "defteam",
    "play_type", "down", "qtr", "score_differential", "half_seconds_remaining",
    "two_point_attempt", "passer_player_id", "rusher_player_id", "receiver_player_id",
    "pass_attempt", "complete_pass", "sack", "interception", "passing_yards",
    "rushing_yards", "receiving_yards", "pass_touchdown", "rush_touchdown",
    "epa", "fumble_lost",
    # which drive each play belongs to and how that drive ended (used for defensive drive-stop rate)
    "fixed_drive", "fixed_drive_result",
    # defensive players credited on each play
    "solo_tackle_1_player_id", "solo_tackle_2_player_id",
    "tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id",
    "assist_tackle_1_player_id", "assist_tackle_2_player_id",
    "assist_tackle_3_player_id", "assist_tackle_4_player_id",
    "tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id",
    "sack_player_id", "half_sack_1_player_id", "half_sack_2_player_id",
    "qb_hit_1_player_id", "qb_hit_2_player_id",
    "interception_player_id",
    "pass_defense_1_player_id", "pass_defense_2_player_id",
    "forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id",
]


# tables with keys, declared here and filled by pandas below
# (plays, player_stats_raw and snap_counts are unkeyed staging copies of the downloaded files)
KEYED_TABLES_SQL = """
DROP TABLE IF EXISTS rosters;
CREATE TABLE rosters (
    player_id  TEXT NOT NULL,
    season     INTEGER NOT NULL,
    years_exp  INTEGER,
    PRIMARY KEY (player_id, season)
);
DROP TABLE IF EXISTS player_ids;
CREATE TABLE player_ids (
    pfr_id     TEXT NOT NULL,
    player_id  TEXT,
    PRIMARY KEY (pfr_id)
);
"""


# download each nflverse dataset, load it into the database and return a status dict for main.py
def run():
    # create the data folder only when the step runs, not when main.py imports this file
    DB_PATH.parent.mkdir(exist_ok=True)

    pbp = nrp.load_pbp(SEASONS).select(PBP_COLUMNS).to_pandas()
    player_stats = nrp.load_player_stats(SEASONS).select([
        "player_id", "player_display_name", "position", "team"
    ]).to_pandas()

    # load each season's roster for years of experience (0 = rookie), renaming gsis_id to match player_id
    rosters = nrp.load_rosters(SEASONS).select([
        "gsis_id", "season", "years_exp"
    ]).to_pandas().rename(columns={"gsis_id": "player_id"})

    # drop roster rows without an id, and keep one row per player per season
    rosters = rosters.dropna(subset=["player_id"]).drop_duplicates(subset=["player_id", "season"])

    # load snap counts for true games played (any offensive, defensive or special teams snap counts as a game)
    snap_counts = nrp.load_snap_counts(SEASONS).select([
        "pfr_player_id", "season", "week", "game_type", "offense_snaps", "defense_snaps", "st_snaps"
    ]).to_pandas()

    # snap counts use PFR ids, so save a table that matches PFR ids to the gsis ids used everywhere else
    player_ids = nrp.load_players().select(["pfr_id", "gsis_id"]).to_pandas()
    player_ids = player_ids.dropna().drop_duplicates(subset="pfr_id").rename(columns={"gsis_id": "player_id"})

    # load the play-by-play data, player stats, rosters and snap counts into the SQLite database
    with sqlite3.connect(DB_PATH) as conn:
        pbp.to_sql("plays", conn, if_exists="replace", index=False)
        player_stats.to_sql("player_stats_raw", conn, if_exists="replace", index=False)
        snap_counts.to_sql("snap_counts", conn, if_exists="replace", index=False)
        conn.executescript(KEYED_TABLES_SQL)
        rosters.to_sql("rosters", conn, if_exists="append", index=False)
        player_ids.to_sql("player_ids", conn, if_exists="append", index=False)

    return {
        "step": "load_pbp",
        "plays": len(pbp),
        "player_stats": len(player_stats),
        "roster_rows": len(rosters),
        "snap_count_rows": len(snap_counts),
        "player_ids": len(player_ids),
    }


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"Loaded {result['plays']} plays, {result['player_stats']} player stats, "
          f"{result['roster_rows']} roster rows and {result['snap_count_rows']} snap count rows")