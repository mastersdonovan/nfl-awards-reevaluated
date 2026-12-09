import sys
from extract.load_pbp import run as load_pbp
from extract.load_awards import run as load_awards
from process.split_seasons import run as split_seasons
from process.position_tables import run as position_tables
from process.candidates import run as candidates


# functions in the order they should be run
STEPS = [
    ("load_pbp", load_pbp),
    ("load_awards", load_awards),
    ("split_seasons", split_seasons),
    ("position_tables", position_tables),
    ("candidates", candidates),
]
# run each step in order, stopping if any step fails
for name, func in STEPS:
    print(f"Running {name}...")
    try: 
        result = func()
    except Exception as e:
        print(f"{name} failed with error: {e}")
        sys.exit(1) 
    print(f"{name} completed: {result}")
        
def show(result): 
    
