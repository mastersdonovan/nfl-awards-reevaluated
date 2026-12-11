from pathlib import Path
import sqlite3

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# a player needs at least this many games to get a row in a position table
MIN_GAMES = 4

# keep only regular-season pass and run plays (no playoffs, kneels or two-point attempts)
reg_plays_sql = """
DROP VIEW IF EXISTS reg_plays;
CREATE VIEW reg_plays AS
SELECT *
FROM plays
WHERE season_type = 'REG'
  AND play_type IN ('pass', 'run')
  AND COALESCE(two_point_attempt, 0) = 0;
"""

# create one row per player with their name and position (299 raw stat rows have no id and are skipped)
players_sql = """
DROP TABLE IF EXISTS players;
CREATE TABLE players (
    player_id    TEXT NOT NULL,
    player_name  TEXT,
    position     TEXT,
    PRIMARY KEY (player_id)
);
INSERT INTO players
SELECT player_id,
       MAX(player_display_name) AS player_name,
       MAX(position)            AS position
FROM player_stats_raw
WHERE player_id IS NOT NULL
GROUP BY player_id;
"""

# count true regular-season games played from snap counts, for players in the players table
# (linemen and special teamers have snaps but no stats, so they are not in players)
games_played_sql = """
DROP TABLE IF EXISTS games_played;
CREATE TABLE games_played (
    player_id  TEXT NOT NULL REFERENCES players(player_id),
    season     INTEGER NOT NULL,
    games      INTEGER,
    PRIMARY KEY (player_id, season)
);
INSERT INTO games_played
SELECT ids.player_id, sc.season, COUNT(DISTINCT sc.week) AS games
FROM snap_counts sc
JOIN player_ids ids ON ids.pfr_id = sc.pfr_player_id
JOIN players pl     ON pl.player_id = ids.player_id
WHERE sc.game_type = 'REG'
  AND sc.offense_snaps + sc.defense_snaps + sc.st_snaps > 0
GROUP BY ids.player_id, sc.season;
"""

# list every defensive stat credited on each play (half sacks count as 0.5)
defensive_credits_sql = """
DROP VIEW IF EXISTS defensive_credits;
CREATE VIEW defensive_credits AS
WITH reg AS (SELECT * FROM plays WHERE season_type = 'REG')
SELECT season, game_id, play_id, solo_tackle_1_player_id AS player_id, 'solo_tackle' AS stat, 1.0 AS credit FROM reg WHERE solo_tackle_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, solo_tackle_2_player_id,          'solo_tackle', 1.0 FROM reg WHERE solo_tackle_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, tackle_with_assist_1_player_id,   'tackle_with_assist', 1.0 FROM reg WHERE tackle_with_assist_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, tackle_with_assist_2_player_id,   'tackle_with_assist', 1.0 FROM reg WHERE tackle_with_assist_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, assist_tackle_1_player_id,        'assist_tackle', 1.0 FROM reg WHERE assist_tackle_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, assist_tackle_2_player_id,        'assist_tackle', 1.0 FROM reg WHERE assist_tackle_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, assist_tackle_3_player_id,        'assist_tackle', 1.0 FROM reg WHERE assist_tackle_3_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, assist_tackle_4_player_id,        'assist_tackle', 1.0 FROM reg WHERE assist_tackle_4_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, tackle_for_loss_1_player_id,      'tfl', 1.0 FROM reg WHERE tackle_for_loss_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, tackle_for_loss_2_player_id,      'tfl', 1.0 FROM reg WHERE tackle_for_loss_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, sack_player_id,                   'sack', 1.0 FROM reg WHERE sack_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, half_sack_1_player_id,            'sack', 0.5 FROM reg WHERE half_sack_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, half_sack_2_player_id,            'sack', 0.5 FROM reg WHERE half_sack_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, qb_hit_1_player_id,               'qb_hit', 1.0 FROM reg WHERE qb_hit_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, qb_hit_2_player_id,               'qb_hit', 1.0 FROM reg WHERE qb_hit_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, interception_player_id,           'interception', 1.0 FROM reg WHERE interception_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, pass_defense_1_player_id,         'pass_defended', 1.0 FROM reg WHERE pass_defense_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, pass_defense_2_player_id,         'pass_defended', 1.0 FROM reg WHERE pass_defense_2_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, forced_fumble_player_1_player_id, 'forced_fumble', 1.0 FROM reg WHERE forced_fumble_player_1_player_id IS NOT NULL
UNION ALL SELECT season, game_id, play_id, forced_fumble_player_2_player_id, 'forced_fumble', 1.0 FROM reg WHERE forced_fumble_player_2_player_id IS NOT NULL;
"""

# drive-stop rate: of the drives where a defender was credited with any stat, the share that ended
# without the offense scoring (anything but a touchdown or field goal: punt, turnover, turnover on downs, etc.)
def_drive_stops_sql = """
DROP TABLE IF EXISTS def_drive_stops;
CREATE TABLE def_drive_stops (
    player_id        TEXT    NOT NULL REFERENCES players(player_id),
    season           INTEGER NOT NULL,
    drives           INTEGER,
    stops            INTEGER,
    drive_stop_rate  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO def_drive_stops
WITH credited_drives AS (
    SELECT DISTINCT dc.player_id, dc.season, p.game_id, p.fixed_drive, p.fixed_drive_result
    FROM defensive_credits dc
    JOIN plays p   ON p.game_id = dc.game_id AND p.play_id = dc.play_id
    JOIN players pl ON pl.player_id = dc.player_id
    WHERE p.fixed_drive IS NOT NULL
)
SELECT player_id, season,
       COUNT(*) AS drives,
       SUM(CASE WHEN fixed_drive_result NOT IN ('Touchdown', 'Field goal') THEN 1 ELSE 0 END) AS stops,
       AVG(CASE WHEN fixed_drive_result NOT IN ('Touchdown', 'Field goal') THEN 1.0 ELSE 0.0 END) AS drive_stop_rate
FROM credited_drives
GROUP BY player_id, season;
"""


# list every play each offensive player was involved in, as a passer, rusher or receiver
player_plays_sql = """
DROP VIEW IF EXISTS player_plays;
CREATE VIEW player_plays AS
SELECT season, game_id, play_id, passer_player_id AS player_id, 'pass' AS role,
       epa, down, qtr, score_differential, half_seconds_remaining
FROM reg_plays WHERE passer_player_id IS NOT NULL
UNION ALL
SELECT season, game_id, play_id, rusher_player_id, 'rush',
       epa, down, qtr, score_differential, half_seconds_remaining
FROM reg_plays WHERE rusher_player_id IS NOT NULL
UNION ALL
SELECT season, game_id, play_id, receiver_player_id, 'target',
       epa, down, qtr, score_differential, half_seconds_remaining
FROM reg_plays WHERE receiver_player_id IS NOT NULL;
"""

# calculate situational EPA for each offensive player (3rd down, 4th quarter, close games, last 2 minutes)
player_situational_sql = """
DROP TABLE IF EXISTS player_situational;
CREATE TABLE player_situational (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    season          INTEGER NOT NULL,
    games           INTEGER,
    total_plays     INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO player_situational
SELECT player_id, season,
       COUNT(DISTINCT game_id)                                         AS games,
       COUNT(*)                                                        AS total_plays,
       SUM(epa)                                                        AS total_epa,
       AVG(epa)                                                        AS epa_per_play,
       AVG(CASE WHEN down = 3                        THEN epa END)     AS third_down_epa,
       AVG(CASE WHEN qtr = 4                         THEN epa END)     AS q4_epa,
       AVG(CASE WHEN ABS(score_differential) <= 8    THEN epa END)     AS close_game_epa,
       AVG(CASE WHEN half_seconds_remaining <= 120   THEN epa END)     AS two_minute_epa
FROM player_plays
GROUP BY player_id, season;
"""

# calculate situational EPA for each defender, flipping the sign since a bad play for the offense is good for the defense
def_situational_sql = """
DROP TABLE IF EXISTS def_situational;
CREATE TABLE def_situational (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    season          INTEGER NOT NULL,
    games           INTEGER,
    total_plays     INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO def_situational
WITH def_plays AS (
    SELECT r.season, r.game_id, -r.epa AS epa, r.down, r.qtr,
           r.score_differential, r.half_seconds_remaining, d.player_id
    FROM reg_plays r
    JOIN (SELECT DISTINCT game_id, play_id, player_id FROM defensive_credits) d
      ON d.game_id = r.game_id AND d.play_id = r.play_id
)
SELECT player_id, season,
       COUNT(DISTINCT game_id)                                         AS games,
       COUNT(*)                                                        AS total_plays,
       SUM(epa)                                                        AS total_epa,
       AVG(epa)                                                        AS epa_per_play,
       AVG(CASE WHEN down = 3                        THEN epa END)     AS third_down_epa,
       AVG(CASE WHEN qtr = 4                         THEN epa END)     AS q4_epa,
       AVG(CASE WHEN ABS(score_differential) <= 8    THEN epa END)     AS close_game_epa,
       AVG(CASE WHEN half_seconds_remaining <= 120   THEN epa END)     AS two_minute_epa
FROM def_plays
GROUP BY player_id, season;
"""

# build the QB table from passing, rushing and situational stats, plus years of experience (0 = rookie)
qb_sql = f"""
DROP TABLE IF EXISTS qb_season;
CREATE TABLE qb_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    attempts        INTEGER,
    completions     INTEGER,
    pass_yards      INTEGER,
    pass_tds        INTEGER,
    interceptions   INTEGER,
    sacks           INTEGER,
    carries         INTEGER,
    rush_yards      INTEGER,
    rush_tds        INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO qb_season
WITH passing AS (
    SELECT passer_player_id AS player_id, season,
           SUM(CASE WHEN sack = 0 THEN pass_attempt ELSE 0 END) AS attempts,
           SUM(complete_pass)                 AS completions,
           SUM(COALESCE(passing_yards, 0))    AS pass_yards,
           SUM(pass_touchdown)                AS pass_tds,
           SUM(interception)                  AS interceptions,
           SUM(sack)                          AS sacks
    FROM reg_plays
    WHERE passer_player_id IS NOT NULL
    GROUP BY passer_player_id, season
),
rushing AS (
    SELECT rusher_player_id AS player_id, season,
           COUNT(*)                           AS carries,
           SUM(COALESCE(rushing_yards, 0))    AS rush_yards,
           SUM(rush_touchdown)                AS rush_tds
    FROM reg_plays
    WHERE rusher_player_id IS NOT NULL
    GROUP BY rusher_player_id, season
)
SELECT pl.player_id, pl.player_name, pa.season,
       COALESCE(g.games, s.games) AS games, r.years_exp, pa.attempts, pa.completions, pa.pass_yards, pa.pass_tds,
       pa.interceptions, pa.sacks,
       COALESCE(ru.carries, 0)    AS carries,
       COALESCE(ru.rush_yards, 0) AS rush_yards,
       COALESCE(ru.rush_tds, 0)   AS rush_tds,
       s.total_epa, s.epa_per_play, s.third_down_epa, s.q4_epa,
       s.close_game_epa, s.two_minute_epa
FROM passing pa
JOIN players pl            ON pl.player_id = pa.player_id
JOIN player_situational s  ON s.player_id = pa.player_id AND s.season = pa.season
LEFT JOIN rushing ru       ON ru.player_id = pa.player_id AND ru.season = pa.season
LEFT JOIN rosters r        ON r.player_id = pa.player_id AND r.season = pa.season
LEFT JOIN games_played g   ON g.player_id = pa.player_id AND g.season = pa.season
WHERE pl.position = 'QB'
  AND COALESCE(g.games, s.games) >= {MIN_GAMES};
"""

# build the RB table from rushing, receiving and situational stats
rb_sql = f"""
DROP TABLE IF EXISTS rb_season;
CREATE TABLE rb_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    carries         INTEGER,
    rush_yards      INTEGER,
    rush_tds        INTEGER,
    targets         INTEGER,
    receptions      INTEGER,
    rec_yards       INTEGER,
    rec_tds         INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO rb_season
WITH rushing AS (
    SELECT rusher_player_id AS player_id, season,
           COUNT(*)                           AS carries,
           SUM(COALESCE(rushing_yards, 0))    AS rush_yards,
           SUM(rush_touchdown)                AS rush_tds
    FROM reg_plays
    WHERE rusher_player_id IS NOT NULL
    GROUP BY rusher_player_id, season
),
receiving AS (
    SELECT receiver_player_id AS player_id, season,
           COUNT(*)                           AS targets,
           SUM(complete_pass)                 AS receptions,
           SUM(COALESCE(receiving_yards, 0))  AS rec_yards,
           SUM(pass_touchdown)                AS rec_tds
    FROM reg_plays
    WHERE receiver_player_id IS NOT NULL
    GROUP BY receiver_player_id, season
)
SELECT pl.player_id, pl.player_name, ru.season,
       COALESCE(g.games, s.games) AS games, r.years_exp, ru.carries, ru.rush_yards, ru.rush_tds,
       COALESCE(re.targets, 0)    AS targets,
       COALESCE(re.receptions, 0) AS receptions,
       COALESCE(re.rec_yards, 0)  AS rec_yards,
       COALESCE(re.rec_tds, 0)    AS rec_tds,
       s.total_epa, s.epa_per_play, s.third_down_epa, s.q4_epa,
       s.close_game_epa, s.two_minute_epa
FROM rushing ru
JOIN players pl            ON pl.player_id = ru.player_id
JOIN player_situational s  ON s.player_id = ru.player_id AND s.season = ru.season
LEFT JOIN receiving re     ON re.player_id = ru.player_id AND re.season = ru.season
LEFT JOIN rosters r        ON r.player_id = ru.player_id AND r.season = ru.season
LEFT JOIN games_played g   ON g.player_id = ru.player_id AND g.season = ru.season
WHERE pl.position = 'RB'
  AND COALESCE(g.games, s.games) >= {MIN_GAMES};
"""

# build the WR/TE table from receiving and situational stats
receiver_sql = f"""
DROP TABLE IF EXISTS receiver_season;
CREATE TABLE receiver_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    position        TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    targets         INTEGER,
    receptions      INTEGER,
    rec_yards       INTEGER,
    rec_tds         INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO receiver_season
WITH receiving AS (
    SELECT receiver_player_id AS player_id, season,
           COUNT(*)                           AS targets,
           SUM(complete_pass)                 AS receptions,
           SUM(COALESCE(receiving_yards, 0))  AS rec_yards,
           SUM(pass_touchdown)                AS rec_tds
    FROM reg_plays
    WHERE receiver_player_id IS NOT NULL
    GROUP BY receiver_player_id, season
)
SELECT pl.player_id, pl.player_name, pl.position, re.season,
       COALESCE(g.games, s.games) AS games, r.years_exp, re.targets, re.receptions, re.rec_yards, re.rec_tds,
       s.total_epa, s.epa_per_play, s.third_down_epa, s.q4_epa,
       s.close_game_epa, s.two_minute_epa
FROM receiving re
JOIN players pl            ON pl.player_id = re.player_id
JOIN player_situational s  ON s.player_id = re.player_id AND s.season = re.season
LEFT JOIN rosters r        ON r.player_id = re.player_id AND r.season = re.season
LEFT JOIN games_played g   ON g.player_id = re.player_id AND g.season = re.season
WHERE pl.position IN ('WR', 'TE')
  AND COALESCE(g.games, s.games) >= {MIN_GAMES};
"""

# group the raw position labels into DL, LB and DB
DL_POSITIONS = ('DE', 'DL', 'DT', 'NT')
LB_POSITIONS = ('ILB', 'LB', 'MLB', 'OLB')
DB_POSITIONS = ('CB', 'DB', 'FS', 'S', 'SAF')

# total each defender's stats for the season and label their position group
defense_sql = f"""
DROP TABLE IF EXISTS def_season;
CREATE TABLE def_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    position        TEXT,
    position_group  TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    solo_tackles    INTEGER,
    total_tackles   INTEGER,
    tfl             INTEGER,
    sacks           REAL,
    qb_hits         INTEGER,
    interceptions   INTEGER,
    pass_breakups   INTEGER,
    forced_fumbles  INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO def_season
WITH totals AS (
    SELECT player_id, season,
           SUM(CASE WHEN stat = 'solo_tackle'   THEN credit ELSE 0 END)  AS solo_tackles,
           SUM(CASE WHEN stat IN ('solo_tackle', 'tackle_with_assist', 'assist_tackle')
                    THEN credit ELSE 0 END)                               AS total_tackles,
           SUM(CASE WHEN stat = 'tfl'           THEN credit ELSE 0 END)  AS tfl,
           SUM(CASE WHEN stat = 'sack'          THEN credit ELSE 0 END)  AS sacks,
           SUM(CASE WHEN stat = 'qb_hit'        THEN credit ELSE 0 END)  AS qb_hits,
           SUM(CASE WHEN stat = 'interception'  THEN credit ELSE 0 END)  AS interceptions,
           SUM(CASE WHEN stat = 'pass_defended' THEN credit ELSE 0 END)  AS pass_breakups,
           SUM(CASE WHEN stat = 'forced_fumble' THEN credit ELSE 0 END)  AS forced_fumbles
    FROM defensive_credits
    GROUP BY player_id, season
)
SELECT pl.player_id, pl.player_name, pl.position,
       CASE WHEN pl.position IN {DL_POSITIONS} THEN 'DL'
            WHEN pl.position IN {LB_POSITIONS} THEN 'LB'
            WHEN pl.position IN {DB_POSITIONS} THEN 'DB'
       END AS position_group,
       t.season, COALESCE(g.games, s.games) AS games, r.years_exp,
       t.solo_tackles, t.total_tackles, t.tfl, t.sacks, t.qb_hits,
       t.interceptions, t.pass_breakups, t.forced_fumbles,
       s.total_epa, s.epa_per_play, s.third_down_epa, s.q4_epa,
       s.close_game_epa, s.two_minute_epa
FROM totals t
JOIN players pl            ON pl.player_id = t.player_id
JOIN def_situational s     ON s.player_id = t.player_id AND s.season = t.season
LEFT JOIN rosters r        ON r.player_id = t.player_id AND r.season = t.season
LEFT JOIN games_played g   ON g.player_id = t.player_id AND g.season = t.season
WHERE pl.position IN {DL_POSITIONS + LB_POSITIONS + DB_POSITIONS}
  AND COALESCE(g.games, s.games) >= {MIN_GAMES};
"""

# build the DL table (QB hits stand in for pressures)
dl_sql = """
DROP TABLE IF EXISTS dl_season;
CREATE TABLE dl_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    position        TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    total_tackles   INTEGER,
    tfl             INTEGER,
    sacks           REAL,
    qb_hits         INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO dl_season
SELECT player_id, player_name, position, season, games, years_exp,
       total_tackles, tfl, sacks, qb_hits,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM def_season
WHERE position_group = 'DL';
"""

# build the LB table
lb_sql = """
DROP TABLE IF EXISTS lb_season;
CREATE TABLE lb_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    position        TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    total_tackles   INTEGER,
    tfl             INTEGER,
    pass_breakups   INTEGER,
    interceptions   INTEGER,
    sacks           REAL,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO lb_season
SELECT player_id, player_name, position, season, games, years_exp,
       total_tackles, tfl, pass_breakups, interceptions, sacks,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM def_season
WHERE position_group = 'LB';
"""

# build the DB table
db_sql = """
DROP TABLE IF EXISTS db_season;
CREATE TABLE db_season (
    player_id       TEXT NOT NULL REFERENCES players(player_id),
    player_name     TEXT,
    position        TEXT,
    season          INTEGER NOT NULL,
    games           INTEGER,
    years_exp       INTEGER,
    total_tackles   INTEGER,
    tfl             INTEGER,
    interceptions   INTEGER,
    pass_breakups   INTEGER,
    total_epa       REAL,
    epa_per_play    REAL,
    third_down_epa  REAL,
    q4_epa          REAL,
    close_game_epa  REAL,
    two_minute_epa  REAL,
    PRIMARY KEY (player_id, season)
);
INSERT INTO db_season
SELECT player_id, player_name, position, season, games, years_exp,
       total_tackles, tfl, interceptions, pass_breakups,
       total_epa, epa_per_play, third_down_epa, q4_epa, close_game_epa, two_minute_epa
FROM def_season
WHERE position_group = 'DB';
"""

# order matters, since each query uses the tables built before it
QUERIES = [
    ("reg_plays", reg_plays_sql),
    ("players", players_sql),
    ("games_played", games_played_sql),
    ("defensive_credits", defensive_credits_sql),
    ("player_plays", player_plays_sql),
    ("player_situational", player_situational_sql),
    ("def_situational", def_situational_sql),
    ("def_drive_stops", def_drive_stops_sql),
    ("qb_season", qb_sql),
    ("rb_season", rb_sql),
    ("receiver_season", receiver_sql),
    ("def_season", defense_sql),
    ("dl_season", dl_sql),
    ("lb_season", lb_sql),
    ("db_season", db_sql),
]

# the position tables reported in the status
POSITION_TABLES = ["qb_season", "rb_season", "receiver_season", "dl_season", "lb_season", "db_season"]


# build every view and table in QUERIES and return a status dict for main.py
def run():
    with sqlite3.connect(DB_PATH) as conn:
        for _, sql in QUERIES:
            conn.executescript(sql)

        # row count of each position table
        rows = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in POSITION_TABLES}

    return {"step": "position_tables", "min_games": MIN_GAMES, "rows": rows}


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"Eligibility filter: at least {result['min_games']} games")
    for table, n in result["rows"].items():
        print(f"  {table}: {n} rows")