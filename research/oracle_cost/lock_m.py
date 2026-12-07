"""M of the locked build under the review-fixed depth models (price_fixed), with the phase oracle.

Inputs: a copy_redesign build (its schedules and step dirs), the price_fixed.json of the same build
(leaf depths under v4, free, multi, tree, multi_all, tree_all), the step6_assemble dir (selector),
the selector constant and builder, the call count N and whether the barrier select is fused.

Per schedule of copy_redesign's best set and per batching variant of batch_overlap (serial, consts,
overlap, both), the financial depth is recomputed from the price_fixed leaf depths with
batch_overlap.one_pass, so the batch fan-out and its overlap use the same fixed models. Then
    iterate = financial + selector + extra + 1 + reflection      (phase oracle: one selector)
    extra   = 1 when fused (g = CCX(control, AF) beside the selector), else 0
    supply  = 4 (iterate CCX) / 1e5, one selector's MBU CCX less (plus the two CCX of g if fused)
    M       = 10 (N max(iterate, supply) + STEP7_OVERHEAD) 1e-7 / T_C
The selector depths are measured here on the assembled selector (selector_mbu.npy), whose gate
list is first checked equal to the MBU transform of a fresh build of the same constant and builder,
so the register list used as io is the right one. The reflection depths come from price_fixed.json.
"serial" is a rebuilt gate list (the replay sees it); "consts", "overlap" and "both" are pricing
changes of batch_overlap and need review as that file says.
Run: python3 -m research.oracle_cost.lock_m <cr_dir> <price_fixed.json or its log> <asm_dir>
     <c,b,yb> <builder> <n_calls> <fused 0|1> <out.json>
"""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from research.oracle_cost import batch_overlap as BO  # noqa: N812
from research.oracle_cost import clifford_charged as CC  # noqa: N812
from research.oracle_cost import copy_charged as CCH  # noqa: N812
from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.phase_oracle import m_of
from research.oracle_cost.step5_selector import W, build_csa_selector_fresh, rows

MODELS = ("v4", "free", "multi", "tree", "multi_all", "tree_all")
VARIANTS = (
    ("serial", False, False),
    ("consts", True, False),
    ("overlap", False, True),
    ("both", True, True),
)


def selector_depths(asm_dir, c, b, yb, builder):
    if builder == "ip":
        from research.oracle_cost.selector_ip import build_csa_selector_ip as build
    else:
        build = build_csa_selector_fresh
    p, regs = build(W, yb, c, b)
    g = np.asarray(rows(p), dtype=np.int32)
    io = sorted(list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]])
    new, qn, st = M.transform(g, p.qubits, io)
    saved = np.load(Path(asm_dir) / "selector_mbu.npy")
    same = saved.shape == new.shape and bool((saved == new).all())
    assert same, "selector_mbu.npy is not the MBU form of this constant and builder"
    gl = new.tolist()
    d, _ = CC.all_models(gl, qn, io)
    depth = dict(
        v4=int(M.depth(gl, qn)),
        free=int(CCH.sched_depth(gl, qn, io, "free")[0]),
        multi=d["multi_copies"],
        tree=d["tree_copies"],
        multi_all=d["multi_all"],
        tree_all=d["tree_all"],
    )
    sha = hashlib.sha256(saved.tobytes()).hexdigest()
    return depth, int(st["ccx_mbu"]), sha


def reflection_depths(asm_dir, target):
    """The controlled reflection's depths, as price_fixed computes them."""
    from research.oracle_cost.price_fixed import leaf_models
    from research.oracle_cost.step2_reflection import make_tree_reflection

    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + 53
    _, spec = make_tree_reflection(n_rand)
    ref_g = np.load(Path(asm_dir) / "reflection_mbu.npy").tolist()
    ref_q = max(spec["qubits"], max(max(r[1:]) for r in ref_g) + 1)
    return leaf_models(ref_g, ref_q, sorted(set(spec["random"]) | {spec["control"]}))[0]


def load_pf(pf_path, asm_dir):
    """price_fixed.json, or its log (leaf lines) when the run is still batching."""
    pf_path = Path(pf_path)
    if pf_path.suffix == ".json":
        pf = json.loads(pf_path.read_text())
        return pf["leaves"], pf["reflection"]["depth"]
    leaves = {}
    for line in pf_path.read_text().splitlines():
        d = json.loads(line)
        if "schedule" in d:
            continue
        ((k, v),) = d.items()
        if k.startswith("unlookup-"):
            leaves[k[len("unlookup-") :]]["unlookup_depth"] = v
        else:
            leaves[k] = v
    target = json.loads((Path(asm_dir) / "target.json").read_text())
    return leaves, reflection_depths(asm_dir, target)


def financial(cr_dir, name, cr, depth_f, depth_i, consts_on, overlap, models=MODELS):
    d = Path(cr_dir) / f"step_{name}"
    source = json.loads((d / "source.json").read_text())
    sch = json.loads((d / "schedule_capped.json").read_text())
    target = json.loads((d / "target.json").read_text())
    consts = (
        frozenset(nd["out"][0] for nd in target["nodes"] if nd["op"] == "const")
        if consts_on
        else frozenset()
    )
    gs = BO.group_sets(source, sch, consts)
    base = sch["resources"]["logical_qubits"] - max(g["scratch"] for g in gs)
    out = {}
    for m in models:
        mode = m.split("_")[0]
        f = {k: {mode: v[m]} for k, v in depth_f.items()}
        i = {k: {mode: v[m]} for k, v in depth_i.items()}
        fl, _, fpk = BO.one_pass(gs, f, mode, sch["widths"], base, cr["cap"], overlap)
        il, _, ipk = BO.one_pass(gs[::-1], i, mode, sch["widths"], base, cr["cap"], overlap)
        out[m] = dict(financial=fl + il, peak_qubits=max(fpk, ipk))
    return out


def main(cr_dir, pf_json, asm_dir, cby, builder, n_calls, fused, out):
    c, b, yb = (int(x) for x in cby.split(","))
    n_calls, fused = int(n_calls), fused not in ("0", "", "no")
    cr = json.loads((Path(cr_dir) / "copy_redesign.json").read_text())
    leaves, ref = load_pf(pf_json, asm_dir)
    fwd = {k: v["depth"] for k, v in leaves.items()}
    inv = {k: v.get("unlookup_depth", v["depth"]) for k, v in leaves.items()}
    sel, sel_ccx, sel_sha = selector_depths(asm_dir, c, b, yb, builder)
    extra = 1 if fused else 0
    # check: with copy_redesign's own leaf depths the serial financial is copy_redesign's
    cr_f = {k: v["depth"] for k, v in cr["leaves"].items()}
    cr_i = {k: v.get("unlookup_depth", v["depth"]) for k, v in cr["leaves"].items()}
    res = dict(
        schema="oracle-cost-lock-m-v1",
        n_calls=n_calls,
        fused=fused,
        selector=dict(c=c, b=b, yb=yb, builder=builder, depth=sel, ccx_mbu=sel_ccx, sha256=sel_sha),
        reflection=ref,
        formula="iterate = financial + selector + extra + 1 + reflection; extra = 1 if fused",
        schedules={},
    )
    names = sorted(set(cr["best_schedule_per_model"].values()))
    for name in names:
        crm = cr["schedules"][name]["by_model"]
        chk = financial(cr_dir, name, cr, cr_f, cr_i, False, False, ("v4", "free", "multi", "tree"))
        for m in ("v4", "free", "multi", "tree"):
            assert chk[m]["financial"] == crm[m]["financial"], (name, m, chk[m], crm[m])
        supply = crm["multi"]["supply_depth"] - 4 * (sel_ccx - (2 if fused else 0)) / 1e5
        rows_ = {}
        for variant, consts_on, overlap in VARIANTS:
            fin = financial(cr_dir, name, cr, fwd, inv, consts_on, overlap)
            rows_[variant] = {}
            for m in MODELS:
                it = fin[m]["financial"] + sel[m] + extra + 1 + ref[m]
                d = max(it, supply)
                rows_[variant][m] = dict(
                    financial=fin[m]["financial"],
                    selector=sel[m],
                    reflection=ref[m],
                    iterate=it,
                    supply_depth=supply,
                    d_eff=d,
                    binds="supply" if supply > it else "depth",
                    m=m_of(n_calls, d),
                    peak_qubits=fin[m]["peak_qubits"],
                )
        res["schedules"][name] = rows_
        print(
            json.dumps(
                {name: {v: {m: round(r[m]["m"], 4) for m in MODELS} for v, r in rows_.items()}}
            ),
            flush=True,
        )
    best, best_serial = {}, {}
    for name, rows_ in res["schedules"].items():
        for variant, per in rows_.items():
            for m, v in per.items():
                if m not in best or v["m"] < best[m]["m"]:
                    best[m] = dict(schedule=name, variant=variant, **v)
                if variant == "serial" and (m not in best_serial or v["m"] < best_serial[m]["m"]):
                    best_serial[m] = dict(schedule=name, variant=variant, **v)
    res["best"], res["best_serial"] = best, best_serial
    Path(out).write_text(json.dumps(res, indent=1) + "\n")
    print(
        json.dumps(
            {
                m: (v["schedule"], v["variant"], v["iterate"], round(v["m"], 4))
                for m, v in best.items()
            }
        )
    )
    print(
        json.dumps(
            {m: (v["schedule"], v["iterate"], round(v["m"], 4)) for m, v in best_serial.items()}
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
