from pathlib import Path
import re
import sqlite3
import pandas as pd

# establish the path to the database file (use the same seasons as load_pbp.py)
SEASONS = list(range(2012, 2026))
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# folder of voting tables copied from PFR (pro-football-reference.com/awards/awards_<season>.htm),
# one text file per season named <season>.txt
RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "awards_raw"

# map the heading above each voting table to a short award code
AWARDS = {
    "NFL AP MVP Voting": "MVP",
    "NFL AP Offensive Player of the Year Voting": "OPOY",
    "NFL AP Defensive Player of the Year Voting": "DPOY",
    "NFL AP Offensive Rookie of the Year Voting": "OROY",
    "NFL AP Defensive Rookie of the Year Voting": "DROY",
}

# columns to keep from each voting table (the stat columns repeat what position_tables.py computes)
# before 2022 each voter named one player, so PFR shows "Votes" and has no "1st Place" column
VOTE_COLUMNS = {"Rk": "vote_rank", "Pos": "position_pfr", "Player": "player_name",
                "Tm": "team", "Vote Pts": "vote_pts", "Votes": "vote_pts",
                "1st Place": "first_place_votes", "Share": "vote_share"}

# first season of ranked ballots (voters rank a top 5 for MVP, top 3 for the other awards)
RANKED_BALLOTS_FROM = 2022

# names PFR spells differently from nflverse, which the cleanup below can't fix: PFR name -> nflverse name
NAME_FIXES = {
    "Patrick Surtain II": "Pat Surtain II",
    "Matt Judon": "Matthew Judon",
}


# one row per vote-getter per award per season; player_id is empty for the few who couldn't be matched,
# so it is a foreign key (which may be empty) but not part of the primary key
AWARD_VOTES_SQL = """
DROP TABLE IF EXISTS award_votes;
CREATE TABLE award_votes (
    season             INTEGER NOT NULL,
    award              TEXT NOT NULL,
    vote_rank          INTEGER,
    position_pfr       TEXT,
    player_name        TEXT NOT NULL,
    team               TEXT,
    vote_pts           REAL,
    vote_share         REAL,
    first_place_votes  INTEGER,
    ranked_ballot      INTEGER,
    pfr_id             TEXT,
    player_id          TEXT REFERENCES players(player_id),
    PRIMARY KEY (season, award, player_name)
);
"""


# group a position label so PFR and nflverse labels can be compared ("LOLB" and "OLB" -> "LB")
def position_group(pos):
    pos = str(pos or "").upper()
    pos = pos[1:] if len(pos) > 2 and pos[0] in "LR" and pos[1:] not in ("B",) else pos
    groups = {"QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE",
            "T": "OL", "OT": "OL", "G": "OL", "OG": "OL", "C": "OL", "OL": "OL",
            "DE": "DL", "DT": "DL", "NT": "DL", "DL": "DL", "EDGE": "DL",
            "LB": "LB", "ILB": "LB", "OLB": "LB", "MLB": "LB",
            "CB": "DB", "S": "DB", "SS": "DB", "FS": "DB", "SAF": "DB", "DB": "DB"}
    return groups.get(pos, pos)


# read one season's copied text into a table of votes
def parse_awards_text(text, season):
    rows = []
    award = None
    header = None
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        heading = line.strip()

        if match := next(
            (code for name, code in AWARDS.items() if name in heading), None
        ):
            award, header = match, None
            continue

        # the column header row starts with "Rk"; the "Games / Passing" row above it is skipped
        if award and cells[0] == "Rk":
            header = cells
            continue

        # data rows start with a rank number
        if award and header and cells[0].isdigit():
            row = dict(zip(header, cells))
            record = {"season": season, "award": award}
            for old, new in VOTE_COLUMNS.items():
                if old in row:
                    record[new] = row[old]
            rows.append(record)

    votes = pd.DataFrame(rows)

    # drop rows that aren't players (2022's MVP voting lists the Bills trainer, with no position)
    votes = votes[votes["position_pfr"].fillna("").str.strip() != ""].copy()

    # with one vote per voter, every vote was a first-place vote; on ranked ballots a blank means none
    ranked = season >= RANKED_BALLOTS_FROM
    if "first_place_votes" not in votes:
        votes["first_place_votes"] = None
    votes["first_place_votes"] = pd.to_numeric(votes["first_place_votes"], errors="coerce")
    votes["vote_pts"] = pd.to_numeric(votes["vote_pts"], errors="coerce")
    votes["first_place_votes"] = votes["first_place_votes"].fillna(0 if ranked else votes["vote_pts"])
    votes["ranked_ballot"] = int(ranked)

    # copies that kept PFR's links look like "[Aaron Rodgers](.../players/R/RodgAa00.htm)":
    # keep the name, and save the PFR id from the link
    links = votes["player_name"].str.extract(r"^\[(?P<name>.+?)\]\((?P<url>[^)]*)\)$")
    votes["pfr_id"] = links["url"].str.extract(r"/players/\w/([^/]+)\.htm", expand=False)
    votes["player_name"] = links["name"].fillna(votes["player_name"])
    votes["team"] = votes["team"].str.replace(r"^\[(.+?)\]\(.*\)$", r"\1", regex=True)

    # convert to numbers ("77.1%" -> 0.771); a few rows have blank points or share, which become empty
    votes["vote_share"] = pd.to_numeric(votes["vote_share"].str.rstrip("%"), errors="coerce") / 100
    votes["vote_rank"] = pd.to_numeric(votes["vote_rank"], errors="coerce")
    return votes


# simplify a name so small spelling differences still match ("Brian Thomas Jr." -> "brian thomas")
def clean_name(name):
    name = NAME_FIXES.get(name, name).lower()
    name = re.sub(r"[.'\-]", "", name)
    name = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", name)
    return " ".join(name.split())


# match each vote-getter to a player_id: by PFR id when the copy has links, otherwise by name
# among the players on that season's rosters
def add_player_ids(votes, conn):
    # 1) PFR id -> player_id, using the crosswalk saved by load_pbp.py
    ids = pd.read_sql("SELECT pfr_id, player_id FROM player_ids", conn)
    votes = votes.merge(ids, on="pfr_id", how="left")

    # 2) name -> player_id, only for players on a roster that season
    players = pd.read_sql("""
        SELECT DISTINCT r.season, p.player_id, p.player_display_name, p.position
        FROM rosters r
        JOIN player_stats_raw p ON p.player_id = r.player_id
    """, conn)
    players["key"] = players["player_display_name"].apply(clean_name)
    players["group"] = players["position"].apply(position_group)
    players = players.drop_duplicates(subset=["season", "player_id"])

    votes["key"] = votes["player_name"].apply(clean_name)
    votes["group"] = votes["position_pfr"].apply(position_group)

    # names unique in that season match on the name alone
    counts = players.groupby(["season", "key"])["player_id"].transform("nunique")
    unique = players[counts == 1][["season", "key", "player_id"]].rename(columns={"player_id": "name_match"})
    votes = votes.merge(unique, on=["season", "key"], how="left")

    # names shared by two players that season (e.g. Lamar Jackson QB and CB) also need the position group to match
    shared = players[counts > 1]
    pos_counts = shared.groupby(["season", "key", "group"])["player_id"].transform("nunique")
    by_position = shared[pos_counts == 1][["season", "key", "group", "player_id"]].rename(columns={"player_id": "pos_match"})
    votes = votes.merge(by_position, on=["season", "key", "group"], how="left")

    votes["shared_name"] = votes["key"].isin(set(shared["key"])) & votes["pos_match"].isna()
    votes["player_id"] = votes["player_id"].fillna(votes["name_match"]).fillna(votes["pos_match"])
    return votes.drop(columns=["key", "group", "name_match", "pos_match"])


# load every season's votes into award_votes and return a status dict for main.py
def run():
    status = {"step": "load_awards", "warnings": {"unmatched vote-getters": []}}
    with sqlite3.connect(DB_PATH) as conn:
        frames = []
        for season in SEASONS:
            path = RAW_DIR / f"{season}.txt"
            if not path.exists():
                raise FileNotFoundError(f"Missing {path}. Copy the voting tables from PFR into it first.")
            frames.append(parse_awards_text(path.read_text(encoding="utf-8"), season))
        votes = add_player_ids(pd.concat(frames, ignore_index=True), conn)
        status["votes"] = len(votes)

        # list any vote-getters that couldn't be matched to a player id, so they can be added to NAME_FIXES
        unmatched = votes[votes["player_id"].isna()]
        for _, r in unmatched.iterrows():
            reason = "name shared by two players" if r["shared_name"] else "name not found"
            status["warnings"]["unmatched vote-getters"].append(f"{r['season']} {r['award']}: {r['player_name']} ({reason})")

        # load the votes into the SQLite database
        conn.executescript(AWARD_VOTES_SQL)
        votes.drop(columns="shared_name").to_sql("award_votes", conn, if_exists="append", index=False)

    return status


# run this step on its own for testing
if __name__ == "__main__":
    result = run()
    print(f"Loaded {result['votes']} award votes")
    for category, lines in result["warnings"].items():
        if lines:
            print(f"{category.capitalize()}:")
            for line in lines:
                print(f"  {line}")