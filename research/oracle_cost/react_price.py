"""M of a copy_redesign build with the opt-in reaction charge (react_charged.py), 12 Dec 2026.

Same composition as lock_m.py (copy_redesign's best schedules, the four batch_overlap variants,
iterate = financial + selector + extra + 1 + reflection, the same T supply and the same M formula);
only the leaf, selector and reflection depths are recomputed, once per react setting:

  off  the repo's rule. Checked three ways before anything is reported:
       (1) every leaf, unlookup leaf, the selector and the reflection give the same depth under
           react_charged(react="off") as under the pinned copy_charged / clifford_charged;
       (2) those depths equal the committed price_fixed.json and lock_m.json of the build;
       (3) every schedule x variant x model row (financial, iterate, supply, M) equals the
           committed lock_m.json.
  mbu  each MBU fix-up costs one reaction before a later X-type use of its controls.
  all  mbu plus the table undo's CZC waiting one reaction for its MX outcomes.

The schedules are copy_redesign's, chosen under the repo's rule; they were not re-optimised for the
reaction charge (a re-batched schedule could be a little shallower under react).

M at another layer time t (seconds per reaction-limited layer), with the T supply fixed at
1e12 T/s as in lock_m:  M(t) = 10 (N max(iterate, supply_100ns 1e-7 / t) + STEP7_OVERHEAD) t / T_C.

Run (inside combo_run for the combination build, plain for the lock):
    python -m research.oracle_cost.react_price <cr_dir> <asm_dir> <price_fixed.json>
        <lock_m.json> <c,b,yb> <builder> <n_calls> <fused 0|1> <out.json>
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

from research.oracle_cost import clifford_charged as CC  # noqa: N812
from research.oracle_cost import copy_charged as CCH  # noqa: N812
from research.oracle_cost import lock_m as LM  # noqa: N812
from research.oracle_cost import react_charged as RC  # noqa: N812
from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.phase_oracle import m_of
from research.oracle_cost.step2_integrate import T_C
from research.oracle_cost.checked_reflection import checked_reflection
from research.oracle_cost.step5_selector import W, build_csa_selector_fresh, rows
from research.oracle_cost.unlookup import STEP7_OVERHEAD

MODELS = ("free", "multi", "tree", "multi_all", "tree_all")
TIMES = (100e-9, 1e-6, 10e-6)


def pinned(gates, qubits, io):
    """The repo's depths for one gate list, from the pinned schedulers."""
    d, _ = CC.all_models(gates, qubits, io)
    return dict(
        free=int(CCH.sched_depth(gates, qubits, io, "free")[0]),
        multi=d["multi_copies"],
        tree=d["tree_copies"],
        multi_all=d["multi_all"],
        tree_all=d["tree_all"],
    )


def all_reacts(gates, qubits, io, name, log):
    """{react: {model: depth}}; asserts react off equals the pinned schedulers."""
    out = {r: RC.leaf_models(gates, qubits, io, r) for r in RC.REACTS}
    ref = pinned(gates, qubits, io)
    assert out["off"] == ref, (name, out["off"], ref)
    for m in MODELS:
        assert out["off"][m] <= out["mbu"][m] <= out["all"][m], (name, m, out)
    log.write(json.dumps({name: out}) + "\n")
    log.flush()
    return out


def selector_gates(asm_dir, c, b, yb, builder):
    if builder == "ip":
        from research.oracle_cost.selector_ip import build_csa_selector_ip as build
    elif builder == "fused":
        from research.oracle_cost.combo_leaves import fused_selector

        d = int(os.environ["ORACLE_COST_COMBO_D"])

        def build(nw, y, cc, bb):
            return fused_selector(nw, cc, bb, d)
    else:
        build = build_csa_selector_fresh
    p, regs = build(W, yb, c, b)
    g = np.asarray(rows(p), dtype=np.int32)
    io = sorted(list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]])
    new, qn, st = M.transform(g, p.qubits, io)
    saved = np.load(Path(asm_dir) / "selector_mbu.npy")
    assert saved.shape == new.shape and bool((saved == new).all()), "selector_mbu.npy differs"
    return new.tolist(), qn, io, int(st["ccx_mbu"]), hashlib.sha256(saved.tobytes()).hexdigest()


def m_at(n, iterate, supply_100ns, t):
    """M at layer time t; the T supply (1e12 T/s) gives supply_100ns 1e-7 / t layers."""
    d = max(iterate, supply_100ns * 1e-7 / t)
    return 10 * (n * d + STEP7_OVERHEAD) * t / T_C


def break_even(n, iterate, supply_100ns):
    """Layer time t at which M = 10."""
    t = T_C / (n * iterate + STEP7_OVERHEAD)
    if iterate >= supply_100ns * 1e-7 / t:
        return t
    return (T_C - n * supply_100ns * 1e-7) / STEP7_OVERHEAD


def main(cr_dir, asm_dir, pf_json, lockm_json, cby, builder, n_calls, fused, out):
    if not __debug__:
        raise RuntimeError("reaction validation requires assertions enabled")
    cr_dir, asm_dir = Path(cr_dir), Path(asm_dir)
    c, b, yb = (int(x) for x in cby.split(","))
    n_calls, fused = int(n_calls), fused not in ("0", "", "no")
    extra = 1 if fused else 0
    cr = json.loads((cr_dir / "copy_redesign.json").read_text())
    pf = json.loads(Path(pf_json).read_text())
    lockm = json.loads(Path(lockm_json).read_text())
    log = open(str(out) + ".log", "w")

    step = sorted(cr_dir.glob("step_*"))[0]
    source = json.loads((step / "source.json").read_text())
    lib, uld = cr_dir / "leaves", cr_dir / "unlookup"
    meta = {k: json.loads((lib / f"{k}.json").read_text()) for k in source["library_keys"]}
    fwd, inv = {}, {}
    counts = {}
    for k, e in meta.items():
        g = np.load(lib / e["gate_file"]).tolist()
        io = sorted({w for r in e["args"] for w in r})
        fwd[k] = all_reacts(g, e["resources"]["qubits"], io, k, log)
        counts[k] = dict(
            op=e["op"],
            mbu=sum(1 for r in g if r[0] == M.MBU),
            mx=sum(1 for r in g if r[0] == RC.MX),
            czc=sum(1 for r in g if r[0] == RC.CZC),
        )
    inv = {k: v for k, v in fwd.items()}
    for f in sorted(uld.glob("*.json")):
        e = json.loads(f.read_text())
        k = e["key"]
        g = np.load(uld / f"{k}.npy").tolist()
        io = sorted({w for r in e["args"] + e["outs"] for w in r})
        inv[k] = all_reacts(g, e["qubits"], io, f"unlookup-{k}", log)
        counts[k].update(
            unlookup_mbu=sum(1 for r in g if r[0] == M.MBU),
            unlookup_mx=sum(1 for r in g if r[0] == RC.MX),
            unlookup_czc=sum(1 for r in g if r[0] == RC.CZC),
        )
    # check (2): react off equals the committed price_fixed.json leaves
    for k, v in pf["leaves"].items():
        for m in MODELS:
            assert fwd[k]["off"][m] == v["depth"][m], (k, m, fwd[k]["off"][m], v["depth"][m])
            want = v.get("unlookup_depth", v["depth"])[m]
            assert inv[k]["off"][m] == want, ("unlookup", k, m)
    assert set(pf["leaves"]) == set(fwd)

    sel_g, sel_q, sel_io, sel_ccx, sel_sha = selector_gates(asm_dir, c, b, yb, builder)
    sel = all_reacts(sel_g, sel_q, sel_io, "selector", log)
    target = json.loads((asm_dir / "target.json").read_text())
    ref_g, ref_q, ref_io = checked_reflection(asm_dir, target, b)
    ref = all_reacts(ref_g, ref_q, ref_io, "reflection", log)
    assert sel_sha == lockm["selector"]["sha256"]
    for m in MODELS:
        assert sel["off"][m] == lockm["selector"]["depth"][m], ("selector", m)
        assert ref["off"][m] == lockm["reflection"][m], ("reflection", m)

    res = dict(
        schema="oracle-cost-react-price-v1",
        n_calls=n_calls,
        fused=fused,
        reacts=RC.REACTS,
        models=MODELS,
        formula="iterate = financial + selector + extra + 1 + reflection (lock_m)",
        selector=dict(c=c, b=b, yb=yb, builder=builder, sha256=sel_sha, ccx_mbu=sel_ccx, depth=sel),
        reflection=ref,
        leaf_counts=counts,
        leaves={k: dict(depth=fwd[k], unlookup_depth=inv[k]) for k in fwd},
        schedules={},
    )
    names = sorted(set(cr["best_schedule_per_model"].values()))
    assert names == sorted(lockm["schedules"]), names
    rows_off_checked = 0
    for name in names:
        crm = cr["schedules"][name]["by_model"]
        supply = crm["multi"]["supply_depth"] - 4 * (sel_ccx - (2 if fused else 0)) / 1e5
        res["schedules"][name] = {}
        for react in RC.REACTS:
            df = {k: v[react] for k, v in fwd.items()}
            di = {k: v[react] for k, v in inv.items()}
            per = {}
            for variant, consts_on, overlap in LM.VARIANTS:
                fin = LM.financial(cr_dir, name, cr, df, di, consts_on, overlap, MODELS)
                per[variant] = {}
                for m in MODELS:
                    it = fin[m]["financial"] + sel[react][m] + extra + 1 + ref[react][m]
                    row = dict(
                        financial=fin[m]["financial"],
                        selector=sel[react][m],
                        reflection=ref[react][m],
                        iterate=it,
                        supply_depth=supply,
                        d_eff=max(it, supply),
                        binds="supply" if supply > it else "depth",
                        m=m_of(n_calls, max(it, supply)),
                        peak_qubits=fin[m]["peak_qubits"],
                    )
                    if react == "off":  # check (3)
                        want = lockm["schedules"][name][variant][m]
                        assert row == want, (name, variant, m, row, want)
                        rows_off_checked += 1
                    per[variant][m] = row
            res["schedules"][name][react] = per
        print(json.dumps({name: "priced"}), flush=True)
    res["rows_off_equal_to_lock_m"] = rows_off_checked

    best = {}
    for react in RC.REACTS:
        best[react] = {}
        for m in MODELS:
            cand = [
                (v[m]["m"], name, variant)
                for name in names
                for variant, v in res["schedules"][name][react].items()
            ]
            _, name, variant = min(cand)
            r = dict(schedule=name, variant=variant, **res["schedules"][name][react][variant][m])
            r["m_at"] = {
                f"{t * 1e9:g} ns": m_at(n_calls, r["iterate"], r["supply_depth"], t) for t in TIMES
            }
            r["break_even_ns"] = break_even(n_calls, r["iterate"], r["supply_depth"]) * 1e9
            best[react][m] = r
    res["best"] = best
    Path(out).write_text(json.dumps(res, indent=1, default=int) + "\n")
    for react in RC.REACTS:
        print(
            react,
            json.dumps(
                {
                    m: (v["schedule"], v["variant"], v["iterate"], round(v["m"], 4))
                    for m, v in best[react].items()
                }
            ),
        )


if __name__ == "__main__":
    main(*sys.argv[1:])
