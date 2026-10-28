from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from scipy import stats


ANALYSIS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ANALYSIS_DIR.parent
DEFAULT_INPUT = PROJECT_DIR / "data"
DEFAULT_OUTPUT = PROJECT_DIR / "data" / "analysis" / "results.json"
WORDLISTS_FILE = PROJECT_DIR / "setup" / "wordlists_full.json"
ITEM_TYPES = ("studied", "critical_lure", "unrelated")
ALPHA = 0.05
GROUP_METRICS = {
    "lure_rate": "False memory rate (critical lures called old)",
    "hit_rate": "Hit rate (studied words called old)",
    "unrelated_rate": "Unrelated false alarm rate",
    "corrected_false_recognition": "Corrected false memory (lure rate minus unrelated rate)",
    "dprime": "d′ (studied vs unrelated)",
}


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def find_session_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(p for p in path.glob("*.json") if p.name != "results.json"))
        elif path.suffix == ".json":
            files.append(path)
    return files


def load_sessions(paths: list[Path], include_incomplete: bool) -> tuple[dict[str, dict[str, Any]], list[str]]:
    sessions: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for path in find_session_files(paths):
        data = load_json(path)
        if not isinstance(data, dict) or "metadata" not in data or "responses" not in data:
            continue
        meta = data["metadata"]
        pid = str(meta["participant_id"])
        if meta.get("status") != "completed" and not include_incomplete:
            warnings.append(f"Skipped {path.name}: status is {meta.get('status')!r}.")
            continue
        if pid in sessions:
            # Keep the most complete session when an ID was reused, e.g. after a restart.
            kept = sessions[pid]
            if len(data["responses"]) <= len(kept["responses"]):
                warnings.append(f"Skipped {path.name}: participant {pid} already loaded from {kept['source']}.")
                continue
            warnings.append(f"Replaced {kept['source']} with {path.name} for participant {pid}.")
        data["source"] = path.name
        sessions[pid] = data
    return dict(sorted(sessions.items())), warnings


def clean_trials(session: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return analysable trials plus a record of every trial or list left out."""
    trials: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    lists_with_lure: set[tuple[str, int]] = set()
    pid = str(session["metadata"]["participant_id"])
    for response in session["responses"]:
        key = (response["language"], int(response["wordlist_id"]), response["word"])
        base = {"participant_id": pid, "language": key[0], "wordlist_id": key[1], "word": key[2]}
        if key in seen:
            exclusions.append({**base, "reason": "Word repeated within the same recognition list; only the first answer is used."})
            continue
        seen.add(key)
        if response["item_type"] not in ITEM_TYPES:
            exclusions.append({**base, "reason": "Recognition word does not match the study list, the lure or the unrelated words (likely a spelling mismatch)."})
            continue
        if response["item_type"] == "critical_lure":
            lists_with_lure.add(key[:2])
        trials.append({
            "language": key[0],
            "language_order": int(response["language_order"]),
            "wordlist_id": key[1],
            "wordlist_position": int(response["wordlist_position"]),
            "word": key[2],
            "item_type": response["item_type"],
            "said_old": response["response"] == "old",
            "rt": float(response["reaction_time_seconds"]),
        })
    for language, wordlist_id in sorted({(t["language"], t["wordlist_id"]) for t in trials} - lists_with_lure):
        exclusions.append({
            "participant_id": pid, "language": language, "wordlist_id": wordlist_id, "word": None,
            "reason": "List has no critical-lure trial (the lure was probably part of the study list).",
        })
    return trials, exclusions


def wilson(k: int, n: int) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    z = stats.norm.ppf(1 - ALPHA / 2)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def summarise(trials: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {t: {"n": 0, "old": 0} for t in ITEM_TYPES}
    for trial in trials:
        counts[trial["item_type"]]["n"] += 1
        counts[trial["item_type"]]["old"] += trial["said_old"]
    rates = {t: (c["old"] / c["n"] if c["n"] else None) for t, c in counts.items()}
    # Log-linear correction (Hautus, 1995) keeps d′ finite when a rate is 0 or 1.
    s, u = counts["studied"], counts["unrelated"]
    hit = (s["old"] + 0.5) / (s["n"] + 1)
    fa = (u["old"] + 0.5) / (u["n"] + 1)
    z_hit, z_fa = stats.norm.ppf(hit), stats.norm.ppf(fa)
    correct = s["old"] + (counts["critical_lure"]["n"] - counts["critical_lure"]["old"]) + (u["n"] - u["old"])
    rt: dict[str, dict[str, float | None]] = {}
    for item_type in ITEM_TYPES:
        rt[item_type] = {}
        for answer, said_old in (("old", True), ("new", False)):
            values = [t["rt"] for t in trials if t["item_type"] == item_type and t["said_old"] == said_old]
            rt[item_type][answer] = statistics.median(values) if values else None
    return {
        "counts": counts,
        "rates": rates,
        "ci": {t: wilson(c["old"], c["n"]) for t, c in counts.items()},
        "hit_rate": rates["studied"],
        "lure_rate": rates["critical_lure"],
        "unrelated_rate": rates["unrelated"],
        "corrected_false_recognition": (
            rates["critical_lure"] - rates["unrelated"]
            if rates["critical_lure"] is not None and rates["unrelated"] is not None else None
        ),
        "dprime": z_hit - z_fa,
        "criterion": -(z_hit + z_fa) / 2,
        "accuracy": correct / len(trials) if trials else None,
        "n_trials": len(trials),
        "median_rt": rt,
    }


def fisher(question: str, test_id: str, groups: list[tuple[str, int, int]]) -> dict[str, Any]:
    (label_a, k_a, n_a), (label_b, k_b, n_b) = groups
    if not n_a or not n_b:
        return {"id": test_id, "question": question, "method": "Fisher's exact test", "status": "not_enough_data"}
    p = float(stats.fisher_exact([[k_a, n_a - k_a], [k_b, n_b - k_b]])[1])
    return {
        "id": test_id,
        "question": question,
        "method": "Fisher's exact test (two-sided), trial level",
        "status": "ok",
        "groups": [{"label": label_a, "k": k_a, "n": n_a}, {"label": label_b, "k": k_b, "n": n_b}],
        "p": p,
        "significant": p < ALPHA,
    }


def participant_tests(trials: list[dict[str, Any]], languages: list[str]) -> list[dict[str, Any]]:
    def count(item_type: str, language: str | None = None) -> tuple[int, int]:
        chosen = [t for t in trials if t["item_type"] == item_type and (language is None or t["language"] == language)]
        return sum(t["said_old"] for t in chosen), len(chosen)

    tests = [fisher(
        "Were trap words called “seen” more often than unrelated words? (the false memory effect, both languages)",
        "drm_effect_all",
        [("Trap words", *count("critical_lure")), ("Unrelated words", *count("unrelated"))],
    )]
    for language in languages:
        tests.append(fisher(
            f"False memory effect in {language.title()}",
            f"drm_effect_{language}",
            [("Trap words", *count("critical_lure", language)), ("Unrelated words", *count("unrelated", language))],
        ))
    if len(languages) == 2:
        a, b = languages
        for item_type, question, test_id in (
            ("critical_lure", "Did the false memory rate differ between the two languages?", "language_lure"),
            ("studied", "Did the hit rate for studied words differ between the two languages?", "language_hits"),
            ("unrelated", "Did false alarms to unrelated words differ between the two languages?", "language_unrelated"),
        ):
            tests.append(fisher(question, test_id, [(a.title(), *count(item_type, a)), (b.title(), *count(item_type, b))]))
    false_rt = [t["rt"] for t in trials if t["item_type"] == "critical_lure" and t["said_old"]]
    true_rt = [t["rt"] for t in trials if t["item_type"] == "studied" and t["said_old"]]
    question = "Were “seen” answers to trap words slower than “seen” answers to words that were really studied?"
    if len(false_rt) >= 2 and len(true_rt) >= 2:
        result = stats.mannwhitneyu(false_rt, true_rt, alternative="two-sided")
        tests.append({
            "id": "rt_false_vs_true",
            "question": question,
            "method": "Mann–Whitney U test (two-sided), trial level",
            "status": "ok",
            "groups": [
                {"label": "False memories (trap words)", "n": len(false_rt), "median": statistics.median(false_rt)},
                {"label": "True memories (hits)", "n": len(true_rt), "median": statistics.median(true_rt)},
            ],
            "statistic": float(result.statistic),
            "p": float(result.pvalue),
            "significant": bool(result.pvalue < ALPHA),
        })
    else:
        tests.append({"id": "rt_false_vs_true", "question": question, "method": "Mann–Whitney U test", "status": "not_enough_data"})
    return tests


def paired_test(question: str, test_id: str, labels: tuple[str, str], pairs: list[tuple[str, float, float]]) -> dict[str, Any]:
    n = len(pairs)
    base = {"id": test_id, "question": question, "method": "Paired t-test (two-sided) with Wilcoxon signed-rank check", "n": n, "labels": list(labels)}
    if n < 2:
        return {**base, "status": "needs_more_participants", "needed": 2}
    a = [x for _, x, _ in pairs]
    b = [y for _, _, y in pairs]
    diffs = [x - y for x, y in zip(a, b)]
    mean_diff = statistics.fmean(diffs)
    sd_diff = statistics.stdev(diffs)
    if sd_diff == 0:
        t_result_p, t_stat, ci = (1.0 if mean_diff == 0 else 0.0), None, (mean_diff, mean_diff)
    else:
        t_result = stats.ttest_rel(a, b)
        t_stat, t_result_p = float(t_result.statistic), float(t_result.pvalue)
        half = stats.t.ppf(1 - ALPHA / 2, n - 1) * sd_diff / math.sqrt(n)
        ci = (mean_diff - half, mean_diff + half)
    wilcoxon_p = None
    if any(diffs):
        wilcoxon_p = float(stats.wilcoxon(a, b, zero_method="wilcox").pvalue)
    return {
        **base,
        "status": "ok",
        "mean_a": statistics.fmean(a),
        "mean_b": statistics.fmean(b),
        "mean_diff": mean_diff,
        "ci_diff": list(ci),
        "t": t_stat,
        "df": n - 1,
        "p": t_result_p,
        "wilcoxon_p": wilcoxon_p,
        "cohens_dz": mean_diff / sd_diff if sd_diff else None,
        "significant": t_result_p < ALPHA,
        "values": [{"participant_id": pid, "a": x, "b": y} for pid, x, y in pairs],
    }


def group_mean(values: list[float], k: int, n: int) -> dict[str, Any]:
    if len(values) >= 2:
        mean = statistics.fmean(values)
        half = stats.t.ppf(1 - ALPHA / 2, len(values) - 1) * statistics.stdev(values) / math.sqrt(len(values))
        return {"mean": mean, "ci": [max(0.0, mean - half), min(1.0, mean + half)], "ci_method": "t, across participants", "n_participants": len(values)}
    # With one person, the only uncertainty we can show is over that person's trials.
    low, high = wilson(k, n)
    return {"mean": values[0] if values else None, "ci": [low, high], "ci_method": "Wilson, across trials", "n_participants": len(values)}


def participants_needed(dz: float, power: float = 0.8) -> int:
    n = 2
    while n < 10_000:
        df = n - 1
        crit = stats.t.ppf(1 - ALPHA / 2, df)
        nc = dz * math.sqrt(n)
        achieved = 1 - stats.nct.cdf(crit, df, nc) + stats.nct.cdf(-crit, df, nc)
        if achieved >= power:
            return n
        n += 1
    return n


def min_detectable_split(n_per_language: int) -> list[dict[str, int]]:
    """Smallest higher count that differs significantly from each lower count (Fisher, two-sided)."""
    rows = []
    for low in range(n_per_language + 1):
        for high in range(low + 1, n_per_language + 1):
            _, p = stats.fisher_exact([[high, n_per_language - high], [low, n_per_language - low]])
            if p < ALPHA:
                rows.append({"low": low, "high": high, "n": n_per_language})
                break
    return rows


def lure_translations() -> dict[int, dict[str, str]]:
    if not WORDLISTS_FILE.exists():
        return {}
    return {
        int(item["id"]): {language: item[language]["critical_lure"] for language in item if isinstance(item[language], dict)}
        for item in load_json(WORDLISTS_FILE)
    }


def participant_lists(session: dict[str, Any], trials: list[dict[str, Any]], themes: dict[int, dict[str, str]]) -> list[dict[str, Any]]:
    by_list: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for trial in trials:
        by_list[(trial["language"], trial["wordlist_id"])].append(trial)
    lists = []
    for block in session["metadata"]["presentation_order"]:
        language = block["language"]
        for position, item in enumerate(block["lists"], start=1):
            wordlist_id = int(item["wordlist_id"])
            items = by_list.get((language, wordlist_id), [])
            lure = next((t for t in items if t["item_type"] == "critical_lure"), None)
            lists.append({
                "language": language,
                "position": position,
                "wordlist_id": wordlist_id,
                "theme": themes.get(wordlist_id, {}).get("english"),
                "study_words": item["study_word_order"],
                "lure": lure["word"] if lure else None,
                "lure_said_old": lure["said_old"] if lure else None,
                "lure_rt": lure["rt"] if lure else None,
                "items": [{"word": t["word"], "type": t["item_type"], "said_old": t["said_old"], "rt": t["rt"]} for t in items],
            })
    return lists


def analyse(sessions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    themes = lure_translations()
    participants: dict[str, Any] = {}
    all_exclusions: list[dict[str, Any]] = []
    per_language: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for pid, session in sessions.items():
        meta = session["metadata"]
        trials, exclusions = clean_trials(session)
        all_exclusions.extend(exclusions)
        languages = list(meta["languages"])
        summaries = {language: summarise([t for t in trials if t["language"] == language]) for language in languages}
        for language in languages:
            per_language[language].append((pid, summaries[language]))
        participants[pid] = {
            "participant_id": pid,
            "source": session["source"],
            "started_at": meta.get("started_at"),
            "ended_at": meta.get("ended_at"),
            "status": meta.get("status"),
            "version": meta.get("experiment_version"),
            "languages": languages,
            "summary": {"all": summarise(trials), **summaries},
            "tests": participant_tests(trials, languages),
            "lists": participant_lists(session, trials, themes),
            "exclusions": exclusions,
        }

    per_language["all"] = [(pid, p["summary"]["all"]) for pid, p in participants.items()]
    by_language = {}
    for language, rows in per_language.items():
        by_language[language] = {}
        for item_type in ITEM_TYPES:
            rates = [s["rates"][item_type] for _, s in rows if s["rates"][item_type] is not None]
            k = sum(s["counts"][item_type]["old"] for _, s in rows)
            n = sum(s["counts"][item_type]["n"] for _, s in rows)
            by_language[language][item_type] = group_mean(rates, k, n)

    pair_counts = Counter(tuple(sorted(p["languages"])) for p in participants.values() if len(p["languages"]) == 2)
    group_tests = []
    if pair_counts:
        a, b = pair_counts.most_common(1)[0][0]
        paired = [p for p in participants.values() if sorted(p["languages"]) == [a, b]]
        for metric, label in GROUP_METRICS.items():
            pairs = [(p["participant_id"], p["summary"][a][metric], p["summary"][b][metric]) for p in paired]
            group_tests.append(paired_test(f"{label}: {a.title()} vs {b.title()}", f"group_language_{metric}", (a.title(), b.title()), pairs))
        pooled = [(p["participant_id"], p["summary"]["all"]["lure_rate"], p["summary"]["all"]["unrelated_rate"]) for p in participants.values()]
        group_tests.insert(0, paired_test("Is there a false memory effect across participants? (lure rate vs unrelated rate)", "group_drm_effect", ("Trap words", "Unrelated words"), pooled))
        ordered = [(p["participant_id"], p["summary"][p["languages"][0]]["lure_rate"], p["summary"][p["languages"][1]]["lure_rate"]) for p in paired]
        group_tests.append(paired_test("Does block order matter? False memory rate in the first vs second language block", "group_order_lure", ("First block", "Second block"), ordered))

    lure_rows: dict[tuple[str, int], dict[str, Any]] = {}
    for p in participants.values():
        for entry in p["lists"]:
            if entry["lure"] is None:
                continue
            row = lure_rows.setdefault((entry["language"], entry["wordlist_id"]), {
                "language": entry["language"], "wordlist_id": entry["wordlist_id"], "lure": entry["lure"],
                "theme": entry["theme"], "shown": 0, "said_old": 0,
            })
            row["shown"] += 1
            row["said_old"] += bool(entry["lure_said_old"])

    lure_counts = Counter(s["counts"]["critical_lure"]["n"] for language, rows in per_language.items() if language != "all" for _, s in rows)
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "n_participants": len(participants),
        "alpha": ALPHA,
        "participants": participants,
        "group": {
            "by_language": by_language,
            "tests": group_tests,
            "lures": sorted(lure_rows.values(), key=lambda r: (r["wordlist_id"], r["language"])),
            "power": [{"dz": dz, "participants": participants_needed(dz)} for dz in (0.3, 0.5, 0.8)],
            "min_detectable_single": min_detectable_split(lure_counts.most_common(1)[0][0]) if lure_counts else [],
        },
        "exclusions": all_exclusions,
    }


ITEM_LABELS = {"studied": "Studied words", "critical_lure": "Trap words (critical lures)", "unrelated": "Unrelated words"}
OUTCOMES = {
    ("studied", True): "True memory",
    ("studied", False): "Missed",
    ("critical_lure", True): "False memory",
    ("critical_lure", False): "Trap rejected",
    ("unrelated", True): "False alarm",
    ("unrelated", False): "Correct rejection",
}
EFFECT_LABELS = {0.3: "Small", 0.5: "Medium", 0.8: "Large"}
SHORT_ITEM_LABELS = {"studied": "Studied", "critical_lure": "Trap word", "unrelated": "Unrelated"}
ANSWERS = {True: "Seen", False: "Not seen"}


def language_label(language: str) -> str:
    return "Both languages" if language == "all" else language.title()


def format_p(p: float | None) -> str:
    if p is None:
        return "n/a"
    if p < 0.001:
        return "p < .001"
    return "p = " + f"{p:.3f}".lstrip("0")


def format_value(metric: str, value: float) -> str:
    return f"{value:.2f}" if metric == "dprime" else f"{value:.0%}"


def verdict(test: dict[str, Any]) -> str:
    if test["status"] != "ok":
        return "Needs more data"
    return "Significant" if test["significant"] else "Not significant"


def test_row(scope: str, test: dict[str, Any]) -> dict[str, Any]:
    row = {
        "scope": scope, "test_id": test["id"], "question": test["question"], "method": test["method"],
        "status": test["status"], "p": test.get("p"), "p_display": format_p(test.get("p") if test["status"] == "ok" else None),
        "verdict": verdict(test), "significant": test.get("significant", False),
    }
    groups = test.get("groups")
    if groups and "k" in groups[0]:
        row["comparison"] = " vs ".join(f"{g['label']}: {g['k']} of {g['n']} ({g['k'] / g['n']:.0%})" for g in groups)
        row.update({"a_label": groups[0]["label"], "a_k": groups[0]["k"], "a_n": groups[0]["n"], "b_label": groups[1]["label"], "b_k": groups[1]["k"], "b_n": groups[1]["n"]})
    elif groups:
        row["comparison"] = " vs ".join(f"{g['label']}: median {g['median']:.2f} s ({g['n']} answers)" for g in groups)
    elif "labels" in test:
        metric = test["id"].replace("group_language_", "").replace("group_order_lure", "lure_rate").replace("group_drm_effect", "lure_rate")
        a, b = test["labels"]
        if test["status"] == "ok":
            row["comparison"] = (
                f"{a}: {format_value(metric, test['mean_a'])} vs {b}: {format_value(metric, test['mean_b'])} "
                f"(mean of {test['n']} participants)"
            )
            row.update({"mean_diff": test["mean_diff"], "ci_low": test["ci_diff"][0], "ci_high": test["ci_diff"][1], "t": test["t"], "df": test["df"], "wilcoxon_p": test["wilcoxon_p"], "cohens_dz": test["cohens_dz"]})
        else:
            row["comparison"] = f"{a} vs {b}: needs at least {test['needed']} participants (have {test['n']})"
    else:
        row["comparison"] = "Not enough answers to compare"
    return row


def flat_tables(results: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Row tables for the results dashboard, one file each."""
    summary, lists, trials, tests = [], [], [], []
    for pid, p in results["participants"].items():
        first, second = (p["languages"] + [None, None])[:2]
        for language in ["all", *p["languages"]]:
            s = p["summary"][language]
            c = s["counts"]
            rt = s["median_rt"]
            summary.append({
                "participant_id": pid, "language": language, "language_label": language_label(language),
                "first_language": language_label(first) if first else None, "second_language": language_label(second) if second else None,
                "date": (p["started_at"] or "")[:10], "version": p["version"],
                "studied_k": c["studied"]["old"], "studied_n": c["studied"]["n"],
                "lure_k": c["critical_lure"]["old"], "lure_n": c["critical_lure"]["n"],
                "unrelated_k": c["unrelated"]["old"], "unrelated_n": c["unrelated"]["n"],
                "hit_rate": s["hit_rate"], "lure_rate": s["lure_rate"], "unrelated_rate": s["unrelated_rate"],
                "correct_rejection_rate": None if s["unrelated_rate"] is None else 1 - s["unrelated_rate"],
                "corrected_false_recognition": s["corrected_false_recognition"],
                "dprime": s["dprime"], "criterion": s["criterion"], "accuracy": s["accuracy"],
                "correct": round(s["accuracy"] * s["n_trials"]) if s["accuracy"] is not None else None, "n_trials": s["n_trials"],
                "median_rt_true_memory": rt["studied"]["old"], "median_rt_false_memory": rt["critical_lure"]["old"],
                "median_rt_trap_rejected": rt["critical_lure"]["new"], "median_rt_correct_rejection": rt["unrelated"]["new"],
            })
        for entry in p["lists"]:
            lists.append({
                "participant_id": pid, "language": entry["language"], "language_label": language_label(entry["language"]),
                "position": entry["position"], "wordlist_id": entry["wordlist_id"], "theme": entry["theme"],
                "lure": entry["lure"], "lure_said_old": entry["lure_said_old"], "lure_rt": entry["lure_rt"],
                "lure_answer": None if entry["lure_said_old"] is None else ANSWERS[entry["lure_said_old"]],
                "study_words": ", ".join(entry["study_words"]),
            })
            for item in entry["items"]:
                trials.append({
                    "participant_id": pid, "language": entry["language"], "language_label": language_label(entry["language"]),
                    "wordlist_id": entry["wordlist_id"], "position": entry["position"], "word": item["word"],
                    "trial_id": f"{pid}|{entry['language']}|{entry['wordlist_id']}|{item['word']}",
                    "item_type": item["type"], "item_label": SHORT_ITEM_LABELS[item["type"]],
                    "said_old": item["said_old"], "answer": ANSWERS[item["said_old"]], "rt": item["rt"],
                    "outcome": OUTCOMES[(item["type"], item["said_old"])],
                })
        tests.extend(test_row(pid, test) for test in p["tests"])
    tests.extend(test_row("group", test) for test in results["group"]["tests"])
    group_rates = [
        {
            "language": language, "language_label": language_label(language), "item_type": item_type, "item_label": ITEM_LABELS[item_type],
            "mean": cell["mean"], "ci_low": cell["ci"][0], "ci_high": cell["ci"][1], "ci_method": cell["ci_method"],
            "n_participants": cell["n_participants"],
        }
        for language, cells in results["group"]["by_language"].items()
        for item_type, cell in cells.items()
    ]
    power = [
        {"dz": row["dz"], "size_label": EFFECT_LABELS.get(row["dz"], ""), "participants": row["participants"], "power": 0.8, "alpha": results["alpha"]}
        for row in results["group"]["power"]
    ]
    exclusions = [
        {"id": f"{e['participant_id']}-{e['language']}-{e['wordlist_id']}-{e['word'] or 'list'}", **e, "language_label": language_label(e["language"])}
        for e in results["exclusions"]
    ]
    return {"summary": summary, "lists": lists, "trials": trials, "tests": tests, "group_rates": group_rates, "power": power, "exclusions": exclusions}


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarise DRM sessions and run significance tests.")
    parser.add_argument("inputs", nargs="*", type=Path, default=[DEFAULT_INPUT], help="Session JSON files or folders (default: data/).")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Where to write results.json.")
    parser.add_argument("--tables", type=Path, help="Also write one JSON row table per dataset of the results dashboard into this folder.")
    parser.add_argument("--include-incomplete", action="store_true", help="Also analyse aborted or errored sessions.")
    args = parser.parse_args()

    sessions, warnings = load_sessions(args.inputs, args.include_incomplete)
    for warning in warnings:
        print("warning:", warning, file=sys.stderr)
    if not sessions:
        print("No completed session files found.", file=sys.stderr)
        return 1
    results = analyse(sessions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"Analysed {results['n_participants']} participant(s) → {args.output}")
    if args.tables:
        args.tables.mkdir(parents=True, exist_ok=True)
        for name, rows in flat_tables(results).items():
            with (args.tables / f"{name}.json").open("w", encoding="utf-8") as handle:
                json.dump(rows, handle, ensure_ascii=False, indent=1)
                handle.write("\n")
        print(f"Wrote dashboard tables → {args.tables}")
    for exclusion in results["exclusions"]:
        print(f"  excluded {exclusion['participant_id']} {exclusion['language']} list {exclusion['wordlist_id']} {exclusion['word'] or ''}: {exclusion['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
