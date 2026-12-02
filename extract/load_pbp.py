from pathlib import Path
import sqlite3 
import nflreadpy as nrp 

#establish the path to the database file
SEASONS = [2024]
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"
DB_PATH.parent.mkdir(exist_ok=True)

# define the columns to extract from the play-by-play data
PBP_COLUMNS = [
    "season", "season_type", "week", "game_id", "play_id", "posteam", "defteam",
    "play_type", "down", "qtr", "score_differential", "half_seconds_remaining",
    "two_point_attempt", "passer_player_id", "rusher_player_id", "receiver_player_id",
    "pass_attempt", "complete_pass", "sack", "interception", "passing_yards",
    "rushing_yards", "receiving_yards", "pass_touchdown", "rush_touchdown",
    "epa", "fumble_lost",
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

pbp = nrp.load_pbp(SEASONS).select(PBP_COLUMNS).to_pandas()
player_stats = nrp.load_player_stats(SEASONS).select([
    "player_id", "player_display_name", "position", "team"
]).to_pandas()

# load the play-by-play data and player stats into the SQLite database
with sqlite3.connect(DB_PATH) as conn: 
    pbp.to_sql("plays", conn, if_exists="replace", index=False)
    player_stats.to_sql("player_stats_raw", conn, if_exists="replace", index=False)
    
print(f"Loaded {len(pbp)} plays and {len(player_stats)} player stats into {DB_PATH}")