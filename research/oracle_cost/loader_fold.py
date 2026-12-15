"""Lever 4 (branch oracle-cost, Dec 7): fold the alias loader's offset X0 into the drift.

Each of the 468 alias normals is built as Z = (bin << 26) + fine + X0 with X0 = -6.75 * 2^40 (const
node), and Z
only feeds the coefficient cmul of its increment. Every log increment is
    inc = cmul_a(Z_common) + cmul_b(Z_idio) + mu      (a, b, mu: the base-2 literals after lever 1),
so the X0 add can go: with Z' = (bin << 26) + fine (>= 0),
    inc' = floor(a Z'_common / 2^40) + floor(b Z'_idio / 2^40) + D,   D = round((a + b) X0 / 2^40 +
    Mu*),
Mu* the exact drift in raw base-2 units (mu_real 2^40 / ln2, mpmath 80 digits, tie margin checked).
Against the
exact model a* z + b* z_i + Mu* the error is the same three kinds as before: two floors (each in
(-1, 0] raw unit),
one constant rounding |D - (a + b) X0 / 2^40 - Mu*| <= 1/2 raw unit (it replaces the drift literal's
own
rounding), and the coefficient literal errors times |z|. The certificate's per-increment formula is
therefore
unchanged in shape; the new constant error, in the natural-log domain, is written under
constants.drift.
Removed: 468 add nodes (Z' + X0) and the X0 const node. The (bin << 26) + fine add stays: its
operands never
overlap, but the IR has no carry-free concatenation and a CX-only leaf for it would need a new
promise validator.
Checks: graph structure (each X0 add feeds only cmuls, each increment is (cmul_a + cmul_b) + drift
with one drift
const), and on 2000 random (Z'_c, Z'_i) pairs over the full alias range the folded increment differs
from the
old one by at most 2 raw units (two floor shifts, each < 1, plus |D - (a + b) X0 / 2^40 - mu| < 1;
the change
is an integer < 3), measured. This is the change against the old circuit, not the error against the
model.
Run: python -m research.oracle_cost.loader_fold <step4_dir> <out_dir> <cap>
"""

import json
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from mpmath import mp, mpf, log, nint

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.primitives import Library
from research.oracle_cost.base2_exp import model_values
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step3_splice import validators

W, FB = 72, 40
F = 1 << FB
TOP = 1 << W
X0 = -7421703487488  # -6.75 * 2^40
RANGE_HI = 13 * F + 3 * F // 2  # Z' < 13.5 * 2^40


def signed(v):
    v %= TOP
    return v - TOP if v >> (W - 1) else v


def archived_constants():
    """Natural-log literals and their archived natural-log errors (A02 bridge
    raw_log_prefix_envelopes, B8x52)."""
    from research.claim_debts_20261022.a2a import clip_split_certificate as A2A  # noqa: N812

    pref = json.loads(A2A.INPUTS["prefixes"].read_text())["cases"]["B8x52"]
    rec = dict(
        common=("actual_common_literal", "common_literal_error_upper"),
        idio=("actual_idio_literal", "idio_literal_error_upper"),
        drift=("actual_drift_literal", "drift_literal_error_upper"),
        initial=("actual_initial_literal", "initial_log_spot_error_upper"),
    )
    out = {}
    for k, (lit, err) in rec.items():
        e = A2A.ex(pref[err])
        out[k] = dict(
            new=int(pref[lit]),
            log_domain_error_upper=float(e),
            log_domain_error_upper_text=mp.nstr(
                mpf(e.numerator) / e.denominator * (1 + mpf(10) ** -20), 30
            ),
        )
    return out


def main(step_dir, out, cap):
    sys.set_int_max_str_digits(0)
    mp.dps = 80
    cap = int(cap)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    prev = json.loads((step_dir / "step4_splice.json").read_text())
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {i: dict(next(calls)) for i, n in enumerate(nodes) if n["op"] != "input"}
    producer = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    consumers = defaultdict(list)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            consumers[a].append(i)

    x0 = [
        i for i, n in enumerate(nodes) if n["op"] == "const" and signed(n["params"]["value"]) == X0
    ]
    assert len(x0) == 1
    x0v = nodes[x0[0]]["out"][0]
    adds = consumers[x0v]
    assert len(adds) == 468 and all(nodes[j]["op"] == "add" for j in adds)
    zp_of = {}
    for j in adds:
        (zp,) = [a for a in nodes[j]["args"] if a != x0v]
        assert nodes[producer[zp]]["op"] == "add"  # (bin << 26) + fine
        z = nodes[j]["out"][0]
        assert all(nodes[c]["op"] == "cmul" for c in consumers[z]), (
            "Z must feed only coefficient cmuls"
        )
        zp_of[z] = zp
    base2 = "proofs" in prev and "constants" in prev["proofs"]
    if base2:
        consts = prev["proofs"]["constants"]
    else:  # natural-log circuit (no lever 1): the archived literals and their error records
        consts = archived_constants()
    a, b, mu = consts["common"]["new"], consts["idio"]["new"], consts["drift"]["new"]
    drift = [
        i for i, n in enumerate(nodes) if n["op"] == "const" and signed(n["params"]["value"]) == mu
    ]
    assert len(drift) == 1
    incs = consumers[nodes[drift[0]]["out"][0]]
    assert len(incs) == 416
    for j in incs:
        (s,) = [x for x in nodes[j]["args"] if x != nodes[drift[0]]["out"][0]]
        cs = sorted(nodes[producer[x]]["params"].get("c") for x in nodes[producer[s]]["args"])
        assert nodes[producer[s]]["op"] == "add" and cs == sorted([a, b]), (
            "increment = (cmul_a + cmul_b) + drift"
        )

    unit = (
        log(2) if base2 else mpf(1)
    )  # one raw unit of the log register is unit * 2^-40 in natural log
    exact_mu = model_values()["drift"] * F / unit
    exact_d = mpf((a + b) * X0) / F + exact_mu
    D = int(nint(exact_d))
    tie = abs(abs(exact_d - D) - mpf("0.5"))
    assert tie > mpf(10) ** -20
    e_d = abs(D - exact_d) * unit / F
    # measured: folded vs old increment on random normals over the alias range (common and idio)
    rnd = random.Random(20261207)
    worst = 0
    for _ in range(2000):
        zc, zi = rnd.randrange(RANGE_HI), rnd.randrange(RANGE_HI)
        old = ((zc + X0) * a >> FB) + ((zi + X0) * b >> FB) + mu
        new = (zc * a >> FB) + (zi * b >> FB) + D
        worst = max(worst, abs(new - old))
    assert worst <= 2, (
        worst
    )  # two floor shifts (each < 1) + |D - (a+b)X0/2^40 - mu| (< 1): an integer < 3
    const_rep = dict(consts)
    const_rep["drift"] = dict(
        old=mu,
        new=D,
        folded=f"round((a + b) X0 / 2^40 + Mu*), X0 = {X0}",
        log_domain_error_upper=float(e_d * (1 + mpf(10) ** -20)),
        log_domain_error_upper_text=mp.nstr(e_d * (1 + mpf(10) ** -20), 30),
        previous_log_domain_error_upper_text=consts["drift"]["log_domain_error_upper_text"],
    )

    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves_dir = out / "leaves"
    lib = Library(leaves_dir, W, FB, {})
    removed = set(adds) | set(x0)
    new_nodes, new_calls = [], []
    for i, n in enumerate(nodes):
        if i in removed:
            continue
        n = dict(n, params=dict(n["params"]), args=[zp_of.get(x, x) for x in n["args"]])
        call = dict(call_of[i]) if n["op"] != "input" else None
        if call is not None:
            call["args"] = [zp_of.get(x, x) for x in call["args"]]
        if i == drift[0]:
            n["params"]["value"] = D % TOP
            call["leaf"] = lib.get(dict(op="const", args=[], params=n["params"], out=[]))[0]
        new_nodes.append(n)
        if call is not None:
            new_calls.append(call)
    ren = {}
    for n in new_nodes:
        for v in n["out"]:
            ren[v] = len(ren)
    for n in new_nodes:
        n["args"], n["out"] = [ren[x] for x in n["args"]], [ren[x] for x in n["out"]]
    for c in new_calls:
        c["args"], c["out"] = [ren[x] for x in c["args"]], [ren[x] for x in c["out"]]
        c["argument_copy_cx"] = 2 * W * len(c["args"])
    seen = set()
    for n in new_nodes:
        assert all(x in seen for x in n["args"]), "use before definition"
        seen.update(n["out"])
    inputs = [n for n in new_nodes if n["op"] == "input"]
    proofs = dict(
        prev.get("proofs", {}),
        constants=const_rep,
        base2=base2,
        loader_fold=dict(
            x0=X0,
            removed_add_nodes=len(adds),
            D=D,
            D_minus_exact=float(D - exact_d),
            sampled_pairs=2000,
            max_increment_change_raw=worst,
        ),
    )
    meta = dict(
        lever=4,
        natural_log_circuit=not base2,
        method="alias offset X0 folded into the drift; Z' = (bin << 26) + fine feeds the cmuls",
        proofs=proofs,
        levers=[x for x in prev.get("levers", [prev.get("lever")]) if x] + [4],
    )
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[n["out"][0] for n in inputs],
        outputs={k: ren[v] for k, v in target["outputs"].items()},
        oracle_cost_lever4=dict(meta, removed_nodes=len(removed)),
    )
    rand = sum(n["params"]["bits"] for n in inputs)
    new_source = dict(
        source,
        values=len(ren),
        inputs=inputs,
        outputs=new_target["outputs"],
        forward_calls=new_calls,
        library=str(leaves_dir),
        library_workspace_relative=str(leaves_dir),
        library_keys=sorted({c["leaf"] for c in new_calls}),
        resources=dict(source["resources"], random_hadamards=rand),
    )
    (out / "target.json").write_text(json.dumps(new_target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    with validators(mapping, leaves_dir) as V7:
        schedule = V7.make_compact_schedule(new_target, new_source, cap)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, tof = C.financial(new_source, new_target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    it, _ = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], rand + 53)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-lever4-loader-fold-v1",
        cap=cap,
        random_bits=rand,
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        supply_depth=supply,
        window_m=window_m(max(it["toffoli_depth"], supply)),
        leaf_toffoli_depth=tof,
        base=str(step_dir),
        **meta,
    )
    (out / "step4_splice.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                cap=cap,
                removed=len(removed),
                D=D,
                e_d=float(e_d),
                worst=worst,
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_ccx=it["ccx"],
                supply=supply,
                window_m=res["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
