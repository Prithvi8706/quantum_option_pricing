"""Reprice a copy_redesign build with the review fixes of Dec 7 (clifford_charged.py): M under six
depth models.

Models (per leaf, then batches, selector and reflection, exactly as copy_redesign.price composes
them):
  v4         step6_mbu.depth, list order, every Clifford free (the v4 reaction-depth count);
  free       copy_charged's commutation scheduler with copies free (scheduler check, as before);
  multi      copies and erases charged, one layer per multi-target CNOT round (clifford_charged,
  charge="copies");
  tree       copies and erases charged, 2-qubit CX doubling trees with the fixed busy rule (finding
  1);
  multi_all  every 2-qubit Clifford charged: copies, erases, other CX, CZ, unlookup CZ, MBU fix-up
  CZ (finding 2);
  tree_all   the same with doubling trees.
"multi" is the headline under the copies-charged convention; "multi_all" is a pessimistic
circuit-model bound.
Batch argument fan-out: copy_charged.fanout_layers of the base price (multi or tree), for both
charges.
Batching: step5_schedule's critical-path batching re-run with each model's own leaf weights (slack 0
and 2), as
copy_redesign does; every schedule is priced under every model and the best per model is reported.
Run: python -m research.oracle_cost.price_fixed <step5_dir> <copy_redesign_dir> <step6_asm_dir>
<out_dir>
"""

import json
import sys
import time
from pathlib import Path

import numpy as np

from research.oracle_cost import clifford_charged as CC  # noqa: N812
from research.oracle_cost import copy_charged as CCH  # noqa: N812
from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost import unlookup as UL  # noqa: N812
from research.oracle_cost.copy_redesign import regroup
from research.oracle_cost.step2_reflection import make_tree_reflection
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector

MODELS = ("v4", "free", "multi", "tree", "multi_all", "tree_all")


def leaf_models(gates, qubits, io):
    free = CCH.sched_depth(gates, qubits, io, "free")[0]
    d, st = CC.all_models(gates, qubits, io)
    depth = dict(
        v4=int(M.depth(gates, qubits)),
        free=int(free),
        multi=d["multi_copies"],
        tree=d["tree_copies"],
        multi_all=d["multi_all"],
        tree_all=d["tree_all"],
    )
    return depth, st["multi_all"]


def fan(k, model):
    return CCH.fanout_layers(k, model.split("_")[0])


def price(source, schedule, fwd, inv, fwd_ccx, inv_ccx, sel, ref, extra_ccx):
    calls = source["forward_calls"]
    fin = {m: 0 for m in MODELS}
    fanl = {m: 0 for m in MODELS}
    ccx = 0
    for grp in schedule["groups"]:
        ks = [calls[i]["leaf"] for i in grp["call_indices"]]
        ccx += sum(fwd_ccx[k] + inv_ccx[k] for k in ks)
        for m in MODELS:
            f = fan(grp["copy_rounds"], m)
            fanl[m] += 2 * f
            fin[m] += max(fwd[k][m] for k in ks) + f + max(inv[k][m] for k in ks) + f
    it_ccx = ccx + extra_ccx
    supply = 4 * it_ccx / 1e5
    out = {}
    for m in MODELS:
        it = fin[m] + 2 * sel[m] + 1 + ref[m]
        out[m] = dict(
            financial=fin[m],
            batch_fanout_layers=fanl[m],
            selector=sel[m],
            reflection=ref[m],
            iterate=it,
            supply_depth=supply,
            d_eff=max(it, supply),
            m_step7=UL.m_step7(max(it, supply)),
            binds="supply" if supply > it else "depth",
        )
    return out, it_ccx


def main(s5_dir, cr_dir, asm_dir, out):
    sys.set_int_max_str_digits(0)
    s5_dir, cr_dir, asm_dir, out = (Path(x).resolve() for x in (s5_dir, cr_dir, asm_dir, out))
    out.mkdir(parents=True, exist_ok=False)
    t0 = time.time()
    target = json.loads((s5_dir / "target.json").read_text())
    step = sorted(cr_dir.glob("step_*"))[0]
    source = json.loads((step / "source.json").read_text())
    mapping = json.loads((step / "replacements.json").read_text())
    cr = json.loads((cr_dir / "copy_redesign.json").read_text())
    lib, uld = cr_dir / "leaves", cr_dir / "unlookup"
    meta = {k: json.loads((lib / f"{k}.json").read_text()) for k in source["library_keys"]}

    fwd, inv, per_leaf = {}, {}, {}
    for k, e in meta.items():
        g = np.load(lib / e["gate_file"]).tolist()
        d, st = leaf_models(g, e["resources"]["qubits"], sorted({w for r in e["args"] for w in r}))
        fwd[k] = d
        per_leaf[k] = dict(op=e["op"], depth=d, charged_all=st)
        print(json.dumps({k: per_leaf[k]}), flush=True)
    inv = dict(fwd)
    inv_ccx = {k: int(e["resources"]["ccx"]) for k, e in meta.items()}
    fwd_ccx = dict(inv_ccx)
    for f in sorted(uld.glob("*.json")):
        e = json.loads(f.read_text())
        k = e["key"]
        g = np.load(uld / f"{k}.npy").tolist()
        d, st = leaf_models(g, e["qubits"], sorted({w for r in e["args"] + e["outs"] for w in r}))
        inv[k] = d
        inv_ccx[k] = e["ccx"]
        per_leaf[k].update(unlookup_depth=d, unlookup_charged_all=st)
        print(json.dumps({f"unlookup-{k}": d}), flush=True)

    p, regs = build_csa_selector(W, YB, COEF, B)
    sel_g = np.load(asm_dir / "selector_mbu.npy").tolist()
    sel_q = max(p.qubits, max(max(r[1:]) for r in sel_g) + 1)
    sel, sel_st = leaf_models(
        sel_g, sel_q, sorted(set(regs["value"]) | set(regs["uniform"]) | {regs["flag"]})
    )
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + 53
    _, spec = make_tree_reflection(n_rand)
    ref_g = np.load(asm_dir / "reflection_mbu.npy").tolist()
    ref_q = max(spec["qubits"], max(max(r[1:]) for r in ref_g) + 1)
    ref, ref_st = leaf_models(ref_g, ref_q, sorted(set(spec["random"]) | {spec["control"]}))
    ul = (
        json.loads((Path(cr["unlookup"]) / "unlookup.json").read_text())
        if Path(cr["unlookup"]).exists()
        else None
    )
    extra_ccx = ul["selector_reflection"]["ccx"] if ul else None
    if extra_ccx is None:
        raise SystemExit(
            "unlookup.json of the copy_redesign input is needed for the selector + reflection CCX"
        )

    cap = cr["cap"]
    schedules = {}
    for wm in ("v4", "multi", "tree", "multi_all", "tree_all"):
        for slack in (0, 2):
            weights = {k: fwd[k][wm] + inv[k][wm] for k in meta}
            sch = regroup(target, source, mapping, lib, cap, weights, slack)
            priced, it_ccx = price(source, sch, fwd, inv, fwd_ccx, inv_ccx, sel, ref, extra_ccx)
            name = f"w{wm}_s{slack}"
            schedules[name] = (sch, priced)
            print(
                json.dumps(
                    dict(
                        schedule=name,
                        batches=len(sch["groups"]),
                        ccx=it_ccx,
                        m={m: round(v["m_step7"], 3) for m, v in priced.items()},
                        iterate={m: v["iterate"] for m, v in priced.items()},
                    )
                ),
                flush=True,
            )
    best = {m: min(schedules, key=lambda n: schedules[n][1][m]["m_step7"]) for m in MODELS}
    for name in set(best.values()):
        (out / f"schedule_{name}.json").write_text(json.dumps(schedules[name][0]))
    res = dict(
        schema="oracle-cost-price-fixed-v1",
        s5=str(s5_dir),
        copy_redesign=str(cr_dir),
        asm=str(asm_dir),
        cap=cap,
        models=MODELS,
        selector=dict(depth=sel, charged_all=sel_st),
        reflection=dict(depth=ref, charged_all=ref_st),
        schedules={
            n: dict(batches=len(s["groups"]), by_model=pr) for n, (s, pr) in schedules.items()
        },
        best_schedule_per_model=best,
        best={m: dict(schedule=best[m], **schedules[best[m]][1][m]) for m in MODELS},
        copy_redesign_best={m: cr["best"][m]["m_step7"] for m in cr["best"]},
        leaves=per_leaf,
        seconds=round(time.time() - t0, 1),
    )
    (out / "price_fixed.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(json.dumps(res["best"], indent=1, default=int))


if __name__ == "__main__":
    main(*sys.argv[1:])
