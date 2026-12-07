import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent

# scripts in the order they should be run
STEPS = [
    ROOT / "extract" / "load_pbp.py",
    ROOT / "extract" / "load_awards.py",
    ROOT / "process" / "split_seasons.py",
    ROOT / "process" / "position_tables.py", 
    ROOT / "process" / "candidates.py"
]
# run each step in order, stopping if any step fails
for step in STEPS:
    print(f"Running {step}")
    result = subprocess.run([sys.executable, str(step)], text=True)
    if result.returncode != 0:
        print(f"Step failed: {step.name}. See the error above.")
        sys.exit(result.returncode)
        

