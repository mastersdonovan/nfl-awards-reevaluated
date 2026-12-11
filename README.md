# Did the Voters Get It Right? A Multifaceted Reevaluation of NFL Awards

Donovan Masters · CS 210 Data Management for Data Science · Rutgers University

A SQLite pipeline that loads 14 NFL regular seasons (2012–2025), builds position-based tables, filters eligible candidates for five AP awards (MVP, OPOY, DPOY, OROY, DROY), ranks them with linear regression and random forest models, and compares those rankings to the real voting results.

## Setup

Requires Python 3.11 or newer.

```bash
git clone https://github.com/mastersdonovan/nfl-awards-reevaluated.git
cd nfl-awards-reevaluated
pip install nflreadpy pandas scikit-learn matplotlib
python main.py
```

`python main.py` builds `data/nfl.db` from scratch and saves the figures to `figures/`. A full run takes several minutes, and most of that time is the play-by-play download.

The award voting files in `data/awards_raw/<season>.txt` were copied by hand from Pro Football Reference and must be present before you run it.

## Pipeline

| Step | Script | Output |
| --- | --- | --- |
| 1 | `extract/load_pbp.py` | plays, player stats, rosters, snap counts, player IDs |
| 2 | `extract/load_awards.py` | award_votes |
| 3 | `process/split_seasons.py` | train / validation / test seasons, balanced across three eras |
| 4 | `process/position_tables.py` | players, games played, situational EPA, drive-stop rate, position tables |
| 5 | `process/candidates.py` | games cutoffs and candidate tables for each award |
| 6 | `analyze/train_models.py` | model_results, plus the model_rankings and award_verdicts views |
| 7 | `process/check_keys.py` | primary key and foreign key check |
| 8 | `analyze/eda.py` | figures/fig1–fig4 |

Each step has a `run()` function that returns a status dict, which `main.py` prints.

## Data sources

- [nflverse / nflreadpy](https://github.com/nflverse/nflreadpy): play-by-play, player stats, rosters, snap counts, player IDs
- [Pro Football Reference](https://www.pro-football-reference.com/awards/): award voting