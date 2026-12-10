from pathlib import Path
import math
import sqlite3
import pandas as pd

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# award codes, matching the ones saved by extract/load_awards.py
AWARDS = ["MVP", "OPOY", "DPOY", "OROY", "DROY"]

# games cutoff = mean games played minus this many games, rounded down, computed each season
# separately for veterans (MVP, OPOY, DPOY) and rookies (OROY, DROY)
GAMES_BELOW_MEAN = 1

# stack the QB, RB and WR/TE tables into one offensive pool, filling stats a position doesn't have with 0
offense_pool_sql = """
DROP TABLE IF EXISTS offense_pool;
CREATE TABLE offense_pool AS
SELECT player_id, player_name, 'QB' AS position, season, games, years_exp,
       attempts, completions, pass_yards, pass_tds,
       interceptions AS interceptions_thrown, sacks AS sacks_taken,
       carries, rush_yards, rush_tds,
       0 AS targets, 0 AS receptions, 0 AS rec_yards, 0 AS rec_tds,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM qb_season
UNION ALL
SELECT player_id, player_name, 'RB', season, games, years_exp,
       0, 0, 0, 0, 0, 0,
       carries, rush_yards, rush_tds,
       targets, receptions, rec_yards, rec_tds,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM rb_season
UNION ALL
SELECT player_id, player_name, position, season, games, years_exp,
       0, 0, 0, 0, 0, 0,
       0, 0, 0,
       targets, receptions, rec_yards, rec_tds,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM receiver_season;
"""

# every eligible defender, with stats from the defensive tables (solo tackles, sacks, interceptions, etc.)
defense_pool_sql = """
DROP TABLE IF EXISTS defense_pool;
CREATE TABLE defense_pool AS
SELECT player_id, player_name, position, position_group, season, games, years_exp,
       solo_tackles, total_tackles, tfl, sacks, qb_hits,
       interceptions, pass_breakups, forced_fumbles,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM def_season;
"""

# offense and defense together for MVP, filling the other side's stats with 0
mvp_pool_sql = """
DROP TABLE IF EXISTS mvp_pool;
CREATE TABLE mvp_pool AS
SELECT player_id, player_name, position, 'offense' AS side, season, games, years_exp,
       attempts, completions, pass_yards, pass_tds, interceptions_thrown, sacks_taken,
       carries, rush_yards, rush_tds, targets, receptions, rec_yards, rec_tds,
       0 AS solo_tackles, 0 AS total_tackles, 0 AS tfl, 0 AS sacks, 0 AS qb_hits,
       0 AS interceptions, 0 AS pass_breakups, 0 AS forced_fumbles,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM offense_pool
UNION ALL
SELECT player_id, player_name, position, 'defense', season, games, years_exp,
       0, 0, 0, 0, 0, 0,
       0, 0, 0, 0, 0, 0, 0,
       solo_tackles, total_tackles, tfl, sacks, qb_hits,
       interceptions, pass_breakups, forced_fumbles,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM defense_pool;
"""


# columns of the offense pool, as they appear in offense_pool
OFFENSE_POOL_COLUMNS = """
    player_id             TEXT NOT NULL REFERENCES players(player_id),
    player_name           TEXT,
    position              TEXT,
    season                INTEGER NOT NULL,
    games                 INTEGER,
    years_exp             INTEGER,
    attempts              INTEGER,
    completions           INTEGER,
    pass_yards            INTEGER,
    pass_tds              INTEGER,
    interceptions_thrown  INTEGER,
    sacks_taken           INTEGER,
    carries               INTEGER,
    rush_yards            INTEGER,
    rush_tds              INTEGER,
    targets               INTEGER,
    receptions            INTEGER,
    rec_yards             INTEGER,
    rec_tds               INTEGER,
    total_epa             REAL,
    epa_per_play          REAL,
    third_down_epa        REAL,
    q4_epa                REAL,
    close_game_epa        REAL,
    two_minute_epa        REAL"""

# columns of the defense pool, as they appear in defense_pool
DEFENSE_POOL_COLUMNS = """
    player_id          TEXT NOT NULL REFERENCES players(player_id),
    player_name        TEXT,
    position           TEXT,
    position_group     TEXT,
    season             INTEGER NOT NULL,
    games              INTEGER,
    years_exp          INTEGER,
    solo_tackles       INTEGER,
    total_tackles      INTEGER,
    tfl                INTEGER,
    sacks              REAL,
    qb_hits            INTEGER,
    interceptions      INTEGER,
    pass_breakups      INTEGER,
    forced_fumbles     INTEGER,
    total_epa          REAL,
    epa_per_play       REAL,
    third_down_epa     REAL,
    q4_epa             REAL,
    close_game_epa     REAL,
    two_minute_epa     REAL"""

# columns of the mvp pool, as they appear in mvp_pool
MVP_POOL_COLUMNS = """
    player_id             TEXT NOT NULL REFERENCES players(player_id),
    player_name           TEXT,
    position              TEXT,
    side                  TEXT,
    season                INTEGER NOT NULL,
    games                 INTEGER,
    years_exp             INTEGER,
    attempts              INTEGER,
    completions           INTEGER,
    pass_yards            INTEGER,
    pass_tds              INTEGER,
    interceptions_thrown  INTEGER,
    sacks_taken           INTEGER,
    carries               INTEGER,
    rush_yards            INTEGER,
    rush_tds              INTEGER,
    targets               INTEGER,
    receptions            INTEGER,
    rec_yards             INTEGER,
    rec_tds               INTEGER,
    solo_tackles          INTEGER,
    total_tackles         INTEGER,
    tfl                   INTEGER,
    sacks                 REAL,
    qb_hits               INTEGER,
    interceptions         INTEGER,
    pass_breakups         INTEGER,
    forced_fumbles        INTEGER,
    total_epa             REAL,
    epa_per_play          REAL,
    third_down_epa        REAL,
    q4_epa                REAL,
    close_game_epa        REAL,
    two_minute_epa        REAL"""

# voting columns added to every candidate table
VOTE_COLUMNS = """
    rookie             INTEGER,
    vote_pts           REAL,
    first_place_votes  INTEGER,
    vote_share         REAL,
    vote_rank          INTEGER,
    won                INTEGER"""

# build one award table: eligible candidates from the pool plus that award's voting results
# (players with no votes get 0, so the model also learns from who voters passed over)
def award_sql(award, pool, pool_columns, rookies_only=False):
    group = "rookie" if rookies_only else "veteran"
    rookie_filter = "AND c.years_exp = 0" if rookies_only else ""
    return f"""
DROP TABLE IF EXISTS {award.lower()}_candidates;
CREATE TABLE {award.lower()}_candidates (
{pool_columns},
{VOTE_COLUMNS},
    PRIMARY KEY (player_id, season)
);
INSERT INTO {award.lower()}_candidates
SELECT c.*,
       CASE WHEN c.years_exp = 0 THEN 1 ELSE 0 END AS rookie,
       COALESCE(v.vote_pts, 0)           AS vote_pts,
       COALESCE(v.first_place_votes, 0)  AS first_place_votes,
       COALESCE(v.vote_share, 0)         AS vote_share,
       v.vote_rank,
       CASE WHEN v.vote_rank = 1 THEN 1 ELSE 0 END AS won
FROM {pool} c
JOIN games_cutoffs gc
       ON gc.season = c.season AND gc.player_group = '{group}'
LEFT JOIN award_votes v
       ON v.player_id = c.player_id AND v.season = c.season AND v.award = '{award}'
WHERE c.games >= gc.cutoff
  {rookie_filter};
"""


# one games cutoff per season for rookies and for veterans
games_cutoffs_sql = """
DROP TABLE IF EXISTS games_cutoffs;
CREATE TABLE games_cutoffs (
    season        INTEGER NOT NULL,
    player_group  TEXT NOT NULL,
    mean          REAL,
    cutoff        INTEGER,
    PRIMARY KEY (season, player_group)
);
"""


# work out each season's games cutoff for veterans and rookies from everyone in the offense and defense pools
def build_games_cutoffs(conn):
    games = pd.read_sql("""
        SELECT season, games, CASE WHEN years_exp = 0 THEN 'rookie' ELSE 'veteran' END AS player_group
        FROM offense_pool
        UNION ALL
        SELECT season, games, CASE WHEN years_exp = 0 THEN 'rookie' ELSE 'veteran' END
        FROM defense_pool
    """, conn)
    cutoffs = games.groupby(["season", "player_group"])["games"].mean().reset_index(name="mean")
    cutoffs["cutoff"] = (cutoffs["mean"] - GAMES_BELOW_MEAN).apply(math.floor)
    conn.executescript(games_cutoffs_sql)
    cutoffs.to_sql("games_cutoffs", conn, if_exists="append", index=False)
    return cutoffs


# order matters, since each query uses the tables built before it
POOL_QUERIES = [
    ("offense_pool", offense_pool_sql),
    ("defense_pool", defense_pool_sql),
    ("mvp_pool", mvp_pool_sql),
]
AWARD_QUERIES = [
    ("mvp_candidates", award_sql("MVP", "mvp_pool", MVP_POOL_COLUMNS)),
    ("opoy_candidates", award_sql("OPOY", "offense_pool", OFFENSE_POOL_COLUMNS)),
    ("dpoy_candidates", award_sql("DPOY", "defense_pool", DEFENSE_POOL_COLUMNS)),
    ("oroy_candidates", award_sql("OROY", "offense_pool", OFFENSE_POOL_COLUMNS, rookies_only=True)),
    ("droy_candidates", award_sql("DROY", "defense_pool", DEFENSE_POOL_COLUMNS, rookies_only=True)),
]


# build the pools, games cutoffs and award tables, then return a status dict for main.py
def run():
    status = {"step": "candidates", "games_below_mean": GAMES_BELOW_MEAN,
              "cutoffs": {}, "candidates": {},
              "warnings": {"vote-getters not in a candidate table": []}}

    with sqlite3.connect(DB_PATH) as conn:
        # build the pools, then the games cutoffs (they need the pools), then the award tables
        for _, sql in POOL_QUERIES:
            conn.executescript(sql)
        cutoffs = build_games_cutoffs(conn)
        for _, sql in AWARD_QUERIES:
            conn.executescript(sql)

        # range of games cutoffs across seasons for rookies and veterans (every season is saved in games_cutoffs)
        ranges = cutoffs.groupby("player_group")["cutoff"].agg(["min", "max"])
        for group, r in ranges.iterrows():
            status["cutoffs"][group] = f"{r['min']}-{r['max']} games"

        # size of each award table, how many vote-getters it caught, and how many winners
        for award in AWARDS:
            table = f"{award.lower()}_candidates"
            rows, with_votes, winners = conn.execute(
                f"SELECT COUNT(*), COUNT(vote_rank), SUM(won) FROM {table}"
            ).fetchone()
            status["candidates"][table] = {"rows": rows, "with_votes": with_votes, "winners": winners}

        # vote-getters missing from the candidate tables (e.g. linemen or under the games minimum)
        not_in_table = status["warnings"]["vote-getters not in a candidate table"]
        for award in AWARDS:
            missing = conn.execute(f"""
                SELECT v.season, v.player_name, v.position_pfr, v.vote_pts
                FROM award_votes v
                LEFT JOIN {award.lower()}_candidates c
                       ON c.player_id = v.player_id AND c.season = v.season
                WHERE v.award = '{award}' AND c.player_id IS NULL
                ORDER BY v.season, v.vote_pts DESC
            """).fetchall()
            for season, name, pos, pts in missing:
                # a few 2025 rows have no vote points listed on PFR
                points = f"{pts:g} pts" if pts is not None else "no points listed"
                not_in_table.append(f"{award} {season}: {name} ({pos}), {points}")

    return status


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"Games cutoffs (mean - {result['games_below_mean']} game, rounded down):")
    for group, cutoff_range in result["cutoffs"].items():
        print(f"  {group}: {cutoff_range}")

    print()
    for table, counts in result["candidates"].items():
        print(f"{table}: {counts['rows']} candidates, {counts['with_votes']} with votes, "
              f"{counts['winners']} winner(s)")

    for category, lines in result["warnings"].items():
        if lines:
            print(f"\n{category.capitalize()}:")
            for line in lines:
                print(f"  {line}")