"""Reads data.csv and prints every number in the paper."""
import csv
import math
import pathlib
import statistics

rows = [r for r in csv.DictReader(open(pathlib.Path(__file__).with_name("data.csv"))) if r["finished"] == "yes"]


def gains(shift=None):
    return [float(r["after_wpm"]) - float(r["before_wpm"]) for r in rows if shift in (None, r["shift"])]


for name in (None, "day", "night"):
    g = gains(name)
    half = 1.645 * statistics.stdev(g) / math.sqrt(len(g))
    print(f"{name or 'everyone'}: n={len(g)} gain={statistics.mean(g):.2f} interval={statistics.mean(g) - half:.2f} to {statistics.mean(g) + half:.2f}")
print("share who got faster:", round(sum(x > 0 for x in gains()) / len(rows), 3))
