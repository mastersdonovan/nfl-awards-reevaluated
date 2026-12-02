from pathlib import Path
import sqlite3

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

reg_plays_sql = """
DROP VIEW IF EXISTS reg_plays;
CREATE VIEW reg_plays AS
SELECT *
FROM plays
WHERE season_type = 'REG'
  AND play_type IN ('pass', 'run')
  AND COALESCE(two_point_attempt, 0) = 0;
"""

players_sql = """
DROP TABLE IF EXISTS players;
CREATE TABLE players AS
SELECT player_id,
       MAX(player_display_name) AS player_name,
       MAX(position)            AS position
FROM player_stats_raw
GROUP BY player_id;
"""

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

player_situational_sql = """
DROP TABLE IF EXISTS player_situational;
CREATE TABLE player_situational AS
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

qb_sql = """
DROP TABLE IF EXISTS qb_season;
CREATE TABLE qb_season AS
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
       s.games, pa.attempts, pa.completions, pa.pass_yards, pa.pass_tds,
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
WHERE pl.position = 'QB';
"""

rb_sql = """
DROP TABLE IF EXISTS rb_season;
CREATE TABLE rb_season AS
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
       s.games, ru.carries, ru.rush_yards, ru.rush_tds,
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
WHERE pl.position = 'RB';
"""

receiver_sql = """
DROP TABLE IF EXISTS receiver_season;
CREATE TABLE receiver_season AS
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
       s.games, re.targets, re.receptions, re.rec_yards, re.rec_tds,
       s.total_epa, s.epa_per_play, s.third_down_epa, s.q4_epa,
       s.close_game_epa, s.two_minute_epa
FROM receiving re
JOIN players pl            ON pl.player_id = re.player_id
JOIN player_situational s  ON s.player_id = re.player_id AND s.season = re.season
WHERE pl.position IN ('WR', 'TE');
"""

# Order matters: each query reads from tables/views built by the ones before it
QUERIES = [
    ("reg_plays", reg_plays_sql),
    ("players", players_sql),
    ("player_plays", player_plays_sql),
    ("player_situational", player_situational_sql),
    ("qb_season", qb_sql),
    ("rb_season", rb_sql),
    ("receiver_season", receiver_sql),
]

with sqlite3.connect(DB_PATH) as conn:
    for name, sql in QUERIES:
        conn.executescript(sql)
        print(f"Built {name}")

    for table in ["qb_season", "rb_season", "receiver_season"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table}: {n} rows")