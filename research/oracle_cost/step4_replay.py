"""Step 4 full replay (branch oracle-cost): a spliced step-4 exponential circuit against the graph
semantics.

For random basis inputs (every declared input uniform in its bit width):
  * every exponential word p in the exact graph evaluation (ir.evaluate) equals the direct
    computation on that
    exponential's remainder r: the d4_s4 native plan from the row file (idea 2) or the lookup
    product (idea 4);
  * execute_compact_parallel replays every emitted gate of the spliced source at its schedule
    (narrow-word
    leaves, where present, are proved on the graph first by step4_narrow.narrow_validators); its
    output word
    must equal the graph evaluation and every input and workspace bit must be restored.
Run: python -m research.oracle_cost.step4_replay <splice_dir> <n_inputs> <out.json> [first_seed]
"""

import json
import random
import sys
import time
from pathlib import Path

from research.oracle_cost.csum_ext import evaluate  # csum-aware; ir.py stays pinned
from research.oracle_cost.step4_exp_splice import LN2, load_row, plan
from research.oracle_cost.step4_lookup_exp import evaluate_w
from research.oracle_cost.step4_narrow import narrow_validators

MASK = (1 << 72) - 1


def signed(x):
    return x - (1 << 72) if x >> 71 else x


def main(splice_dir, n, out, first=0):
    sys.set_int_max_str_digits(0)
    splice_dir = Path(splice_dir).resolve()
    target = json.loads((splice_dir / "target.json").read_text())
    source = json.loads((splice_dir / "source.json").read_text())
    schedule = json.loads((splice_dir / "schedule_capped.json").read_text())
    mapping = json.loads((splice_dir / "replacements.json").read_text())
    idea = target["oracle_cost_step4"]["idea"]
    if idea == 2:
        _, rows, thresholds = load_row()
        direct = lambda r: plan(r, rows, thresholds)  # noqa: E731
    else:
        tab = {
            k: [row[0] for row in v] for k, v in target["tables"].items() if k.startswith("exp_")
        }
        tab["exp_lo"] = list(range(1 << 13))
        direct = lambda r: evaluate_w(r + 1, tab)  # noqa: E731
    nodes = target["nodes"]
    producer = {v: i for i, nd in enumerate(nodes) for v in nd["out"]}
    pairs = []  # (p value, r value) per exponential
    for nd in nodes:
        if nd["op"] != "shift":
            continue
        p = nd["args"][0]
        # walk back from p to the remainder r = sub(x, cmul(k, LN2)); stop there
        stack, seen, r = [producer[p]], set(), None
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j)
            q = nodes[j]
            if (
                q["op"] == "sub"
                and nodes[producer[q["args"][1]]]["op"] == "cmul"
                and nodes[producer[q["args"][1]]]["params"]["c"] == LN2
            ):
                assert r in (None, q["out"][0])
                r = q["out"][0]
                continue
            stack.extend(producer[x] for x in q["args"])
        assert r is not None
        pairs.append((p, r))
    assert len(pairs) == 416
    rows_out = []
    for seed in range(int(first), int(first) + int(n)):
        rnd = random.Random(2000 + seed)
        inputs = {
            nd["params"]["name"]: rnd.getrandbits(nd["params"]["bits"])
            for nd in nodes
            if nd["op"] == "input"
        }
        _, vals = evaluate(target, inputs, trace=True)
        direct_ok = all(vals[p] == direct(signed(vals[r])) & MASK for p, r in pairs)
        rs = [signed(vals[r]) for _, r in pairs]
        ref = {name: vals[v] & MASK for name, v in target["outputs"].items()}
        t0 = time.time()
        with narrow_validators(mapping, splice_dir / "leaves") as V:
            got = V.execute_compact_parallel(target, source, schedule, inputs)
        row = dict(
            seed=seed,
            exp_words_match_direct=bool(direct_ok),
            r_min=min(rs),
            r_max=max(rs),
            circuit_equals_graph=got["values"] == ref,
            restored=got["all_input_and_workspace_bits_restored"],
            seconds=round(time.time() - t0, 1),
        )
        rows_out.append(row)
        print(json.dumps(row), flush=True)
        if not (row["exp_words_match_direct"] and row["circuit_equals_graph"] and row["restored"]):
            break
    ok = all(
        x["exp_words_match_direct"] and x["circuit_equals_graph"] and x["restored"]
        for x in rows_out
    )
    Path(out).write_text(
        json.dumps(dict(splice_dir=str(splice_dir), rows=rows_out, all_ok=ok), indent=1) + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
