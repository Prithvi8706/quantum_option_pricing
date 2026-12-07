"""Step 3 full replay (branch oracle-cost): the spliced alias-loader circuit against the graph
semantics.

For random basis inputs (every declared input uniform in its bit width):
  * every loaded normal word in the exact graph evaluation (ir.evaluate) equals the alias rule
    computed directly
    from the table: bin = own[idx] if coin < keep[idx] else alias[idx]; Z = bin * 2^fine + fine -
    RANGE * 2^40;
  * execute_compact_parallel replays every emitted gate of the spliced source at its schedule; its
    output word
    must equal the graph evaluation and every input and workspace bit must be restored.
Run: python -m research.oracle_cost.step3_replay <splice_dir> <alias_law_dir> <n_inputs> <out.json>
"""

import json
import random
import sys
import time
from fractions import Fraction
from pathlib import Path

from research.oracle_cost.csum_ext import evaluate  # csum-aware; ir.py stays pinned
from research.oracle_cost.step3_splice import CORRELATION, validators

MASK = (1 << 72) - 1


def main(splice_dir, law_dir, n, out):
    sys.set_int_max_str_digits(0)
    splice_dir, law_dir = Path(splice_dir).resolve(), Path(law_dir)
    target = json.loads((splice_dir / "target.json").read_text())
    source = json.loads((splice_dir / "source.json").read_text())
    schedule = json.loads((splice_dir / "schedule_capped.json").read_text())
    mapping = json.loads((splice_dir / "replacements.json").read_text())
    law = json.loads((law_dir / "alias_law.json").read_text())
    table = target["tables"]["alias"]
    fine_bits = law["loader"]["fine_bits"]
    offset = int(Fraction(law["loader"]["range"]) * (1 << 40))
    normals = [
        nd["args"][0]
        for nd in target["nodes"]
        if nd["op"] == "cmul" and nd["params"]["c"] in CORRELATION
    ]
    rows = []
    for seed in range(int(n)):
        r = random.Random(1000 + seed)
        inputs = {
            nd["params"]["name"]: r.getrandbits(nd["params"]["bits"])
            for nd in target["nodes"]
            if nd["op"] == "input"
        }
        _, vals = evaluate(target, inputs, trace=True)
        direct_ok = True
        for k, z in enumerate(normals):
            idx, coin, fine = (inputs[f"alias_{s}_{k}"] for s in ("index", "coin", "fine"))
            keep, own, alias = table[idx]
            b = own if coin < keep else alias
            want = ((b << fine_bits) + fine - offset) & MASK
            direct_ok &= (vals[z] & MASK) == want
        ref = {name: vals[v] & MASK for name, v in target["outputs"].items()}
        t0 = time.time()
        with validators(mapping, splice_dir / "leaves") as V:
            got = V.execute_compact_parallel(target, source, schedule, inputs)
        row = dict(
            seed=seed,
            normals_match_alias_rule=bool(direct_ok),
            circuit_equals_graph=got["values"] == ref,
            restored=got["all_input_and_workspace_bits_restored"],
            seconds=round(time.time() - t0, 1),
        )
        rows.append(row)
        print(json.dumps(row), flush=True)
        if not (
            row["normals_match_alias_rule"] and row["circuit_equals_graph"] and row["restored"]
        ):
            break
    ok = all(
        x["normals_match_alias_rule"] and x["circuit_equals_graph"] and x["restored"] for x in rows
    )
    Path(out).write_text(
        json.dumps(dict(splice_dir=str(splice_dir), rows=rows, all_ok=ok), indent=1) + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
