# Optional: generate synthetic failing cases for train

Use when baseline.py warns that train has fewer than ~20 failing cases.
Run your coding agent interactively (`copilot` or `claude`), then ask: "Follow .optimizer/procedures/generate-synthetic-cases.md, N=15".

1. Read `.optimizer/data/train.jsonl`, the diagnoses if any, `.optimizer/architecture.md` and the
   agent docs. Do not read anything outside the repository.
2. Write N new questions close to the real failure patterns (same kind of user, same data),
   each with `expected_facts` you verified with the read-only data check command
   (`data_check.command` in the config). Drop any question whose facts you could not verify.
3. Write them to `.optimizer/data/synthetic.candidates.jsonl` with `"origin": "synthetic"` and ids
   `s001`, `s002`, ... Stop.

The human then:
1. reviews each line and appends the accepted ones to `.optimizer/data/train.jsonl`;
2. runs `python .optimizer/scripts/ledger.py rehash` (data/ is a protected path);
3. runs the baseline on them twice so the train filter has a reference:
   `python .optimizer/scripts/eval.py --candidates c000 --split train --ids s001,s002,...` (twice).
   Synthetic cases the baseline already passes are useless for train: remove them.
Synthetic cases go to train only: never to val, guard or test.
