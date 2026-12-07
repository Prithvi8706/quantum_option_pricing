"""Step 2 full replay (branch oracle-cost): run the whole compiled financial circuit, archived and
new.

For each random basis input (every declared source input drawn uniformly in its bit width, the
compiler's input contract), compact_parallel_v7.execute_compact_parallel replays every emitted gate
of
the archived A10 B8x52 min-depth source at its 4,460,479-qubit schedule, and of a step-2 source at
its own
schedule: forward batches, output copy, reversed batches. The new circuit must give the same output
words
and restore every input and workspace bit. This checks the integrated circuit end to end, not only
the
replaced leaves one by one. The selector and reflection are not in this replay (they are checked in
step2_reflection.py).
Run: python -m research.oracle_cost.step2_replay <step_dir> <n_inputs> <out.json>
"""

import json
import random
import sys
import time
from pathlib import Path

from research.oracle_cost.step2_integrate import A10
from research.oracle_cost.step2_swap import patched_validators


def main(step_dir, n, out):
    step_dir = Path(step_dir).resolve()
    import research.controlled_source_completion.compact_parallel_v7 as V7  # noqa: N812

    target = json.loads((A10 / "target.json").read_text())
    old_source = json.loads((A10 / "source.json").read_text())
    old_schedule = json.loads((A10 / "schedule_capped.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    schedule = json.loads((step_dir / "schedule_capped.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    rows = []
    for seed in range(int(n)):
        r = random.Random(seed)
        inputs = {
            node["params"]["name"]: r.getrandbits(node["params"]["bits"])
            for node in target["nodes"]
            if node["op"] == "input"
        }
        t0 = time.time()
        with patched_validators({}, A10 / "leaves"):
            old = V7.execute_compact_parallel(target, old_source, old_schedule, inputs)
        t1 = time.time()
        with patched_validators(mapping, step_dir / "leaves"):
            new = V7.execute_compact_parallel(target, source, schedule, inputs)
        t2 = time.time()
        row = dict(
            seed=seed,
            same_outputs=old["values"] == new["values"],
            new_restored=new["all_input_and_workspace_bits_restored"],
            old_restored=old["all_input_and_workspace_bits_restored"],
            outputs=len(new["values"]),
            seconds=[round(t1 - t0, 1), round(t2 - t1, 1)],
        )
        rows.append(row)
        print(json.dumps(row), flush=True)
        if not (row["same_outputs"] and row["new_restored"]):
            break
    Path(out).write_text(
        json.dumps(
            dict(
                step_dir=str(step_dir),
                rows=rows,
                all_ok=all(x["same_outputs"] and x["new_restored"] for x in rows),
            ),
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
