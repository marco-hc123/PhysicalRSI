"""Verify the December 13 simulation results offline. Never import a policy."""
import argparse
import ast
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "experiments/policy_evaluation_20261213"
DEV = ROOT / "experiments/v2_development_20261206"
G = DATA / "generalization"
A = DATA / "architecture"
P = DATA / "pickup"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(ok, label):
    if not ok:
        raise ValueError(label)


def close(x, y):
    check(math.isclose(float(x), float(y), abs_tol=1e-8), (x, y))


def success(row):
    return row["success"] in ("True", "1")


@lru_cache(None)
def policy(name):
    raw = (ROOT / name).read_bytes()
    nodes = sum(isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp))
                for n in ast.walk(ast.parse(raw)))
    return sha(raw), nodes


def receipts():
    meta = json.loads((ROOT / "provenance/policy-evaluation-20261213.json").read_bytes())
    for name, item in meta["members"].items():
        check(sha((ROOT / name).read_bytes()) == item["sha256"], name)
        if item["transformation"] == "original bytes":
            check(item["sha256"] == item["source_sha256"], name)
    scores = {}
    for line in (DATA / "native-receipts.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        key = sha(item["raw"].encode())
        check(key == item["sha256"] and key not in scores, "receipt hash")
        raw = json.loads(item["raw"])
        detail = raw["details"]["0"]
        close(raw["score"], 100 * detail["score"])
        scores[key] = (raw["score"], detail["success"])
    return scores


def check_runs(scores, records):
    seen = {}
    for row in records:
        score, won = scores[row["native_sha256"]]
        field = next(k for k in ("score_100", "score", "online_score") if k in row)
        close(row[field], score)
        check((row.get("online_success", row.get("success")) in ("1", "True")) == won,
              row["run_id"])
        identity = row["layout_sha256"], row["native_sha256"], row["batch"]
        check(seen.setdefault(row["run_id"], identity) == identity, row["run_id"])
        if "source_sha256" in row and "code" in row:
            check(policy(row["code"])[0] == row["source_sha256"], row["code"])


def matrix(records):
    table = defaultdict(dict)
    for row in records:
        key = row["task"], row["cohort"], row["index"], row["layout_sha256"]
        check(row["arm"] not in table[key], key)
        table[key][row["arm"]] = row
    check(len({k[3] for k in table}) == len(table), "layout identity")
    return table


def compare(row, differences):
    close(mean(differences), row["mean_delta"])
    wins = sum(d > 0 for d in differences)
    losses = sum(d < 0 for d in differences)
    check((wins, differences.count(0), losses) ==
          tuple(int(row[k]) for k in ("wins", "ties", "losses")), row)
    return wins, losses


def subset(table, row):
    return [k for k in sorted(table) if row["task"] in ("both", k[0])
            and row["cohort"] in ("all", k[1])]


def paired(table, file, count, bootstrap=False):
    effects = rows(file)
    check(len(effects) == count, file)
    if bootstrap:
        import numpy as np
        rng = np.random.default_rng(20261212)
    for r in effects:
        keys = subset(table, r)
        check(len(keys) == int(r["n"]), r)
        if "layouts" in r:
            check(set(r["layouts"].split()) == {k[2] for k in keys}, r)
        deltas = [float(table[k][r["left"]]["score_100"]) -
                  float(table[k][r["right"]]["score_100"]) for k in keys]
        compare(r, deltas)
        if bootstrap:
            # The frozen analysis used one random stream in the CSV's row order.
            groups = defaultdict(list)
            for k, delta in zip(keys, deltas):
                groups[k[:2]].append(delta)
            totals = np.zeros(10000)
            for group in sorted(groups):
                d = np.asarray(groups[group])
                totals += d[rng.integers(0, len(d), (10000, len(d)))].sum(axis=1)
            lo, hi = np.percentile(totals / len(keys), [2.5, 97.5])
            close(lo, r["lower95"])
            close(hi, r["upper95"])


def generalization(scores, records, online):
    table = matrix(records)
    check(len(records) == 624 and len(table) == 89, "test matrix")
    check(Counter(r["batch"] for r in records) == {"57": 133, "58": 58, "60": 433},
          "historical references")
    check(len({r["run_id"] for r in records}) == 594, "test run count")
    old = rows(DATA.parent / "feedback_modalities_20261203/layouts.csv")
    check(len(old) == 59, "December 3")
    for r in old:
        block = table[r["task"], r["cohort"], r["layout"], r["layout_sha256"]]
        for arm in ("P0", "C", "D"):
            if r[arm + "_native_sha256"]:
                check(block[arm]["native_sha256"] == r[arm + "_native_sha256"], r["layout"])
            else:
                check((r["task"], r["layout"], arm) == ("classify_objects", "formal/8", "D"),
                      "historical missing cell")
                close(block[arm]["score_100"], 15)
    check(not {k[3] for k in table}.intersection(
          r["layout_sha256"] for r in rows(DEV / "episodes.csv")), "development overlap")
    paired(table, G / "paired-effects.csv", 46)
    choices = rows(G / "selection.csv")
    old_rounds = {(r["task"], r["arm"], r["round"]): r for r in rows(DEV / "rounds.csv")}
    for r in choices:
        key = r["task"], r["arm"], r["round"]
        check((ROOT / r["code"]).is_file(), r["code"])
        if key != ("classify_objects", "V2_Transfer", "4"):
            prior = old_rounds[key]
            check(prior["code"] == r["code"] and prior["success"] == r["successes"], key)
            close(prior["mean"], r["mean"])
    ranked = Counter((r["arm"], r["task"]) for r in rows(DEV / "candidate-decisions.csv")
                     if r["selection_key"] != "null")
    tasks = ("classify_objects", "stack_bowls", "general_pickup")
    for arm, counts in (("Bo8", [3, 7, 8]), ("V2_Scratch", [6, 8, 8])):
        check([ranked[arm, t] for t in tasks] == counts, arm)
    last = json.loads((G / "transfer-round4.json").read_bytes())
    c1, c2 = last["candidates"]
    check(c1["receipts"].count(None) == 1 and c1["selection_key"] is None, "candidate 1")
    close(mean(scores[h][0] for h in c2["receipts"]), c2["selection_key"][0])
    check(c2["selection_key"][0] == 41 < last["selection_key"][0] == 50.5,
          "transfer selection")
    check([r["code"] for r in choices if r["arm"] == "V2_Transfer" and
           int(r["round"]) >= 2] == [last["code"]] * 3, "transfer version")
    missing = rows(G / "online-missing.csv")
    ids = {(r["task"], r["index"]) for r in missing}
    check(len(online) == len(missing) == len(ids) == 15 and
          all(r["status"] == "technical_missing" and not r["online_score"] for r in missing)
          and ids == {(r["task"], r["index"]) for r in online}, "online supplement")
    for r in online:
        peak = table[r["task"], "heldout", r["index"], r["layout_sha256"]]["V2_Peak"]
        close(r["peak_score"], peak["score_100"])
        close(r["peak_time_s"], peak["wall_s"])
        check(int(r["api_requests"]) <= 3, r["index"])
    check(sum(int(r["api_requests"]) for r in online) == 43, "online calls")
    close(sum(float(r["online_api_usd"]) for r in online), 1.084434)
    for k, value in (("online_score", 2), ("peak_score", 70.67),
                     ("online_time_s", 208.52), ("peak_time_s", 148.83)):
        close(round(mean(float(r[k]) for r in online), 2), value)
    print("89 layouts, 624 rows / 594 runs, 46 comparisons, 15 matched online trials.")
    return table


def architecture(table, records, runs, bootstrap):
    arch = matrix(records)
    check(len(arch) == 59 and all(len(group) == 13 for group in arch.values()), "architecture")
    check(len(runs) == len({r["run_id"] for r in runs}) == 505, "new runs")
    tests = {r["run_id"] for r in runs if r["cohort"] != "dev"}
    check(len(tests) == 265 and tests == {r["run_id"] for r in records if r["batch"] == "61"},
          "test run count")
    for k, group in arch.items():
        for arm in ("V2_R4", "V2_Peak", "C", "D", "Bo8", "V2_R0"):
            ref = {"V2_R4": "V2_Scratch", "V2_R0": "P0"}.get(arm, arm)
            check(group[arm]["run_id"] == table[k][ref]["run_id"], (k, arm))
    for r in rows(A / "scores.csv"):
        matched = [arch[k][r["arm"]] for k in subset(arch, r)]
        close(mean(float(x["score_100"]) for x in matched), r["mean"])
        check(len(matched) == int(r["n"]) and sum(map(success, matched)) == int(r["successes"]), r)
        if r["with_boolop"]:
            check({policy(x["code"])[1] for x in matched} == {int(r["with_boolop"])}, r)
    development = rows(DEV / "episodes.csv")
    for r in rows(A / "rounds.csv"):
        digest, branches = policy(r["code"])
        check(digest == r["source_sha256"] and branches == int(r["branches_with_boolop"]), r)
        if r["split"] == "dev":
            sample = [float(x["score"]) for x in development if x["code"] == r["code"]]
        else:
            sample = [float(group["V2_R" + r["round"]]["score_100"]) for k, group in arch.items()
                      if k[:2] == (r["task"], r["split"])]
        check(len(sample) == int(r["n"]), r)
        close(mean(sample), r["mean_score"])
    candidates = rows(A / "candidates.csv")
    check(Counter((r["arm"], r["admitted"]) for r in candidates) ==
          {("A", "True"): 7, ("A", "False"): 1, ("B", "True"): 15, ("B", "False"): 1},
          "admissions")
    for r in candidates:
        if r["code"]:
            check(policy(r["code"])[1] == int(r["nodes"]), r)
            check(set(r["changed"].split()) <= set(r["allowed"].split()), r)
    paired(arch, A / "paired-effects.csv", 90, bootstrap)
    delta = {}
    for r in rows(A / "classification.csv"):
        group = arch["classify_objects", "unseen", r["index"], r["layout_sha256"]]
        for arm in ("R2", "R4"):
            close(group["V2_" + arm]["score_100"], r[arm])
        delta[r["index"]] = float(r["R4"]) - float(r["R2"])
        close(delta[r["index"]], r["R4_minus_R2"])
    check(len(delta) == 15 and sum(delta.values()) == -290 and
          sum(x for x in delta.values() if x < 0) == -355 and
          sorted(k.split("/")[-1] for k, x in delta.items() if x == -85) == ["102", "109", "114"],
          "classification losses")
    print("59 layouts x 13 policies, 505 new runs, 90 comparisons" +
          (" including bootstrap intervals." if bootstrap else "."))
    return arch


def pickup(arch, records):
    by_case = defaultdict(dict)
    repeat = {}
    old = {k[3]: group for k, group in arch.items() if k[0] == "general_pickup"}
    check(len({r["run_id"] for r in records}) == len(records) == 204, "pickup runs")
    check(sum(r["batch"] == "62" and r["stage"] == "initial" for r in records) == 117,
          "new pickup trials")
    codes = {h: {g["V2_" + h]["code"] for g in old.values()} for h in ("R2", "R4")}
    check(all(len(paths) == 1 for paths in codes.values()), "historical pickup versions")
    for r in records:
        i, h = r["case_id"], r["variant"]
        if h in ("R2", "R4"):
            code, = codes[h]
            if r["stage"] == "initial" and r["cohort"] != "dev":
                ref = old[r["layout_sha256"]]
                check(ref["V2_" + h]["run_id"] == r["run_id"], (i, h))
        else:
            code = (P / "code" / (h + ".py")).relative_to(ROOT).as_posix()
        check(policy(code)[0] == r["source_sha256"], (i, h))
        if r["stage"] == "initial":
            by_case[i][h] = r
        else:
            repeat[i, h] = r
    check(len(by_case) == 39 and all(len(g) == 5 and len({x["layout_sha256"] for x in g.values()}) == 1
                                      for g in by_case.values()), "initial groups")
    cases = {i for i, g in by_case.items() if
             len({success(g[h]) for h in ("R2", "R4", "P_fallback", "P_no_flat")}) > 1}
    check(cases == {"4", "13", "29"} and set(repeat) ==
          {(i, h) for i in cases for h in ("R2", "R4", "P_fallback")}, "repeat selection")
    flips = {(i, h) for (i, h), r in repeat.items() if success(r) != success(by_case[i][h])}
    check(flips == {("4", "R4"), ("13", "P_fallback"), ("29", "R4")}, "repeat outcomes")
    for r in rows(P / "audit.csv"):
        key = r["case_id"], r["variant"]
        first = by_case[key[0]][key[1]]
        result = repeat[key] if r["stage"] == "B" else first
        check(result["native_sha256"] == r["native_sha256"] and
              result["layout_sha256"] == r["layout_sha256"] and success(result) == success(r), key)
    planners = rows(P / "planners.csv")
    check(len(planners) == 117 and {r["case_id"] for r in planners
          if r["variant"] == "P_fallback" and r["flat_triggered"] == "1"} == {"4", "33"},
          "initial fallback calls")
    groups = defaultdict(list)
    for g in by_case.values():
        cohort = g["R2"]["cohort"]
        groups[{"dev": "Dev-10", "heldout": "Heldout-15", "unseen": "Unseen-14"}[cohort]].append(g)
        if cohort != "dev":
            groups["Blind-29"].append(g)
    for r in rows(P / "scores.csv"):
        values = [g[r["variant"]] for g in groups[r["subset"]]]
        check(len(values) == int(r["n"]) and sum(map(success, values)) == int(r["successes"]), r)
        close(mean(float(x["score_100"]) for x in values), r["mean"])
    effects = rows(P / "paired-effects.csv")
    check(len(effects) == 80, "pickup comparisons")
    for r in effects:
        diffs = [100 * (success(g[r["left"]]) - success(g[r["right"]])) for g in groups[r["subset"]]]
        wins, losses = compare(r, diffs)
        n = wins + losses
        tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / (2 ** n)
        close(min(1, 2 * tail), r["exact_mcnemar_p"])
    print("39 pickup layouts, 78 reused runs, 117 new trials, 9 repeats, 3 flips, 80 comparisons.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true", help="recompute architecture intervals with NumPy")
    args = parser.parse_args()
    scores = receipts()
    general, arch, probe = [rows(folder / "results.csv") for folder in (G, A, P)]
    online, runs = rows(G / "online.csv"), rows(A / "runs.csv")
    check_runs(scores, general + arch + probe + online + runs)
    table = generalization(scores, general, online)
    pickup(architecture(table, arch, runs, args.bootstrap), probe)


if __name__ == "__main__":
    main()
