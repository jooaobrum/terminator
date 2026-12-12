"""The plain-text screens the scripts print: 06 (`terminator baseline`) and 12 (`terminator final`). Kept apart
from the scripts that compute them so the snapshot tests can draw them (criterion 63)."""
import subprocess

from common import ROOT, plain


def current_branch() -> str:
    out = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() or "main"


def final_report(verdict: dict, n_test: int, guard_rows: list, branch: str, title: bool = False) -> str:
    """Screen 12: the result in four lines, the verdict, the branch and the diff command, then one next step."""
    cid = verdict["candidate"]
    t, g = verdict["test_pass_rate"], verdict["test_guidelines_rate"]
    gained, lost = len(verdict["test_flips_to_pass"]), len(verdict["test_flips_to_fail"])
    passed = sum(1 for r in guard_rows if r["passed"] and r["guidelines_ok"])
    regressions = len(verdict["guard_failures"])
    lines = ([f"Final eval of {cid}: {n_test} test + {len(guard_rows)} guard cases"] if title else []) + [
        f"  test pass rate: baseline {t['baseline']:.0%} \u2192 {cid} {t['candidate']:.0%}   (+{gained} cases, {lost} lost)",
        f"  guidelines on test: {g['baseline']:.0%} \u2192 {g['candidate']:.0%}",
        f"  guard: {passed}/{len(guard_rows)} pass, {regressions} regression{'s' * (regressions != 1)}",
        "",
    ]
    if verdict["generalizes"]:
        lines += ["Generalizes: merge the branch after reviewing the diff.",
                  f"  branch: optimizer/{cid}   diff: git diff {branch}...optimizer/{cid}",
                  f"next: git diff {branch}...optimizer/{cid}"]
    else:
        lines += ["Does NOT generalize: do not merge. Record why in .optimizer/lessons/harness-lessons.md.",
                  "next: nothing to merge; read .optimizer/lessons/"]
    if verdict["guard_failures"]:
        lines.insert(-1, f"  guard cases failing once: {', '.join(verdict['guard_failures'])} (rerun them before merging)")
    return plain("\n".join(lines))


def baseline_report(labels: dict, sizes: dict, threshold: int, flaky_rate: float, test_sha256: str,
                    run_id, warnings: list) -> str:
    """Screen 06, after the progress line: the labels, the splits, the threshold, the frozen test set, warnings."""
    count = lambda label: sum(v == label for v in labels.values())  # noqa: E731
    lines = ["", "Baseline done.",
             f"  labels: {count('stable-pass')} stable-pass, {count('stable-fail')} stable-fail, {count('flaky')} flaky",
             f"  splits: test {sizes['test']} (private), train {sizes['train']}, val {sizes['val']} (private), "
             f"guard {sizes['guard']} (private)" + (f", flaky {sizes['flaky']} (not gating)" if sizes["flaky"] else ""),
             f"  promotion threshold: net +{threshold} cases on val (flaky rate {flaky_rate:.0%})",
             f"  test set frozen: sha256 {test_sha256[:4]}\u2026{test_sha256[-4:]} (only you can run it: terminator final)"]
    lines += [f"  {w}" for w in warnings]  # the MLflow run id is in MLflow (run c000-baseline), not on screen 06
    return plain("\n".join(lines))
