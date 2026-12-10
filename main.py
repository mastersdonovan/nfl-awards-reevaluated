import sys
from extract.load_pbp import run as load_pbp
from extract.load_awards import run as load_awards
from process.split_seasons import run as split_seasons
from process.position_tables import run as position_tables
from process.candidates import run as candidates
from process.check_keys import run as check_keys
from analyze.train_models import run as train_models
from analyze.eda import run as eda


# functions in the order they should be run
STEPS = [
    ("load_pbp", load_pbp),
    ("load_awards", load_awards),
    ("split_seasons", split_seasons),
    ("position_tables", position_tables),
    ("candidates", candidates),
    ("train_models", train_models),
    ("check_keys", check_keys),
    ("eda", eda),
]


# parse through the results, printing the step name, any warnings, and the key-value pairs in the result dict
def show(result):
    for key, value in result.items():
        if key == "step":
            continue
        elif key == "warnings":
            for category, lines in value.items():
                if lines:
                    print(f"\t{category} ({len(lines)}):")
                    for line in lines:
                        print(f"\t\t{line}")
        elif isinstance(value, dict):
            print(f"\t{key}:")
            for subkey, subvalue in value.items():
                print(f"\t\t{subkey}: {subvalue}")
        else:
            print(f"\t{key}: {value}")


# run each step in order, stopping if any step fails
def main():
    for name, func in STEPS:
        print(f"Running {name}...")
        try:
            result = func()
        except Exception as e:
            print(f"{name} failed with error: {e}")
            sys.exit(1)
        show(result)


if __name__ == "__main__":
    main()