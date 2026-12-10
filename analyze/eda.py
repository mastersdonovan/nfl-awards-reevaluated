from pathlib import Path
import sqlite3
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd 

# establish the path to the database file
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "nfl.db"

# folder for saved figures, next to data/
FIGURES_DIR = Path(__file__).resolve().parents[1] / "figures"

# league average EPA per play by season for passes and runs, with lines where later eras start
def league_epa_by_season(conn):
    df = pd.read_sql("""
    SELECT season, play_type, AVG(epa) AS avg_epa
    FROM reg_plays
    GROUP BY season, play_type
    """, conn)
    fig, ax = plt.subplots(figsize = (8, 4.5))
    for play_type, rows in df.groupby("play_type"):
        ax.plot(rows["season"], rows["avg_epa"], marker = "o", label = play_type)
        
    # dashed lines where era 2 and 3 begin 
    for era_start, label in ((2018, "Era 2"), (2022, "Era 3")):
        ax.axvline(x=era_start - 0.5, color="gray", linestyle="dashed")
        ax.text(era_start - 0.4, ax.get_ylim()[1] - 0.01, label, rotation=90, color="gray", va="top")
    ax.set_title("League Average EPA per Play by Season")
    ax.set_xlabel("Season")
    ax.set_ylabel("EPA per Play")
    ax.legend()
    
    path = FIGURES_DIR / "fig1_league_epa_by_season.png"
    fig.savefig(path, dpi = 150, bbox_inches = "tight")
    plt.close(fig)  
    return path.name

# establish figures directoory, run the EDA and return a dict for main.py
def run():
    FIGURES_DIR.mkdir(exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        fig1 = league_epa_by_season(conn)
    return {"step": "eda", "figures": [fig1]}

# run this step on its own for testing 
if __name__ == "__main__":
    result = run()
    print(f"Saved figures: {', '.join(result['figures'])}")