from pathlib import Path
import re
import sqlite3
import pandas as pd

#establish the path to the database file (use the same seasons as load_pbp.py)
SEASONS = [2024]
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# folder of voting tables copied from PFR (pro-football-reference.com/awards/awards_<season>.htm),
# one text file per season named <season>.txt
RAW_DIR = Path(__file__).resolve().parent / "awards_raw"

# map the heading above each voting table to a short award code
AWARDS = {
    "NFL AP MVP Voting": "MVP",
    "NFL AP Offensive Player of the Year Voting": "OPOY",
    "NFL AP Defensive Player of the Year Voting": "DPOY",
    "NFL AP Offensive Rookie of the Year Voting": "OROY",
    "NFL AP Defensive Rookie of the Year Voting": "DROY",
}

# columns to keep from each voting table (the stat columns repeat what build_tables computes)
VOTE_COLUMNS = {"Rk": "vote_rank", "Pos": "position_pfr", "Player": "player_name",
                "Tm": "team", "Vote Pts": "vote_pts", "1st Place": "first_place_votes",
                "Share": "vote_share"}

# names PFR spells differently from nflverse, which the cleanup below can't fix: PFR name -> nflverse name
NAME_FIXES = {
    "Patrick Surtain II": "Pat Surtain II",
}


# read one season's copied text into a table of votes
def parse_awards_text(text, season):
    rows = []
    award = None
    header = None
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        heading = line.strip()

        # a heading starts a new award's table
        if heading in AWARDS:
            award, header = AWARDS[heading], None
            continue

        # the column header row starts with "Rk"; the "Games / Passing" row above it is skipped
        if award and cells[0] == "Rk":
            header = cells
            continue

        # data rows start with a rank number
        if award and header and cells[0].isdigit():
            row = dict(zip(header, cells))
            rows.append({"season": season, "award": award,
                         **{new: row[old] for old, new in VOTE_COLUMNS.items()}})

    votes = pd.DataFrame(rows)

    # convert to numbers ("77.1%" -> 0.771)
    votes["vote_share"] = pd.to_numeric(votes["vote_share"].str.rstrip("%")) / 100
    for col in ["vote_rank", "vote_pts", "first_place_votes"]:
        votes[col] = pd.to_numeric(votes[col])
    return votes


# simplify a name so small spelling differences still match ("Brian Thomas Jr." -> "brian thomas")
def clean_name(name):
    name = NAME_FIXES.get(name, name).lower()
    name = re.sub(r"[.'\-]", "", name)
    name = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", name)
    return " ".join(name.split())


# match each vote-getter to a player_id using the players who played that season
def add_player_ids(votes, conn):
    players = pd.read_sql("""
        SELECT DISTINCT player_id, player_display_name
        FROM player_stats_raw
        WHERE player_id IS NOT NULL
    """, conn)
    players["key"] = players["player_display_name"].apply(clean_name)

    # names shared by two players that season can't be matched safely, so flag them instead
    counts = players["key"].value_counts()
    shared = set(counts[counts > 1].index)
    players = players[~players["key"].isin(shared)]

    votes["key"] = votes["player_name"].apply(clean_name)
    votes = votes.merge(players[["key", "player_id"]], on="key", how="left")
    votes["shared_name"] = votes["key"].isin(shared)
    return votes.drop(columns="key")


if __name__ == "__main__":
    with sqlite3.connect(DB_PATH) as conn:
        frames = []
        for season in SEASONS:
            path = RAW_DIR / f"{season}.txt"
            if not path.exists():
                raise SystemExit(f"Missing {path}. Copy the voting tables from PFR into it first.")
            frames.append(parse_awards_text(path.read_text(encoding="utf-8"), season))

        votes = add_player_ids(pd.concat(frames, ignore_index=True), conn)

        # load the votes into the SQLite database
        votes.drop(columns="shared_name").to_sql("award_votes", conn, if_exists="replace", index=False)

    print(f"Loaded {len(votes)} award votes into {DB_PATH}")
    print(votes.groupby(["season", "award"]).size().to_string())

    # list any vote-getters that couldn't be matched to a player id, so they can be added to NAME_FIXES
    unmatched = votes[votes["player_id"].isna()]
    if len(unmatched):
        print(f"\n{len(unmatched)} vote-getters had no player id match:")
        for _, r in unmatched.iterrows():
            reason = "name shared by two players" if r["shared_name"] else "name not found"
            print(f"  {r['season']} {r['award']}: {r['player_name']} ({reason})")