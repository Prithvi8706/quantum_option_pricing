"""Lever 2 (branch oracle-cost, Dec 7): measurement-based unlookup of every table lookup in the
inverse pass.

Until now the executor ran each leaf's one gate list in both passes, so every lookup paid its full
select-swap cost
twice. In the inverse pass the lookup's output register holds exactly T[a] (the forward pass XORed
it onto zero and
every later node that read it has already been uncomputed). It can then be erased by measurement
(Gidney,
arXiv:1905.07682, appendix C; Berry et al., Quantum 3, 208 (2019), appendix C):
  1. measure every output bit in the X basis (kind 8, MX): outcome vector m, the register is reset
  to 0, and the
     branch for address a picks up the phase (-1)^(m . T[a]);
  2. decode the high h address bits into 2^h one-hot flags F and the low l = q - h bits into 2^l
  one-hot flags G
     (the same binary-tree decoder as alias_leaf, (2^h - 2) + (2^l - 2) Toffolis, Toffoli depth
     max(h, l) - 1);
  3. for every address a = (hi, lo) with parity(m & T[a]) = 1, CZ(F_hi, G_lo) (kind 9, CZC(F, G, a):
  a Clifford whose
     presence is decided classically from m; it hits exactly the branch a and cancels its phase);
  4. uncompute both decoders; step6_mbu.transform turns every undo Toffoli into a measured uncompute
  (kind 7).
Toffolis per call: (2^h - 2) + (2^l - 2), against the forward select-swap leaf's count. h = ceil(q /
2).

Checks per lookup leaf (all exact):
  * static: step6_mbu.static_check on the rewritten list (every MBU finds t = a AND b, every private
    wire returns
    to label 0), kinds 8 and 9 passed through;
  * lanes, exhaustive over all 2^q addresses at once (one lane per address, higher address bits
    random): output
    register preset to T[a]; for random, all-0 and all-1 MX outcomes, each with random, all-0 and
    all-1 MBU
    outcomes, the final phase is 0 on every lane, the output register and all private wires are 0,
    the address
    is unchanged, and no MBU found t != a AND b;
  * the unlookup leaf needs no more qubits than the forward leaf (so the batch packing of the
    inverse pass holds).
Accounting (new, replaces 2 x leaf in step6_assemble.financial): per batch, forward depth max +
inverse depth max,
forward CCX + inverse CCX, the inverse of a lookup call being its unlookup leaf. Selector and
reflection are taken
unchanged from the step-6 assembly (iterate - financial). Depth convention as step6_mbu.depth, with
kind 9 merging
levels like a CZ and kind 8 free.
Run: python -m research.oracle_cost.unlookup <step6_asm_dir> <out_dir>
"""

import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.alias_leaf import Alloc, _fan
from research.oracle_cost.lever_replay import CZC, MX
from research.oracle_cost.step2_integrate import N_CALLS, OVERHEAD_LAYERS, T_C, window_m

W = 72
STEP7_OVERHEAD = (
    597_280  # window state preparation layers after step 7 (results/oracle_cost/step7_run001)
)


def m_step7(d_eff):
    return 10 * (N_CALLS * d_eff + STEP7_OVERHEAD) * 1e-7 / T_C


def decoder(rows, bits, al):
    """One-hot decoder of the address wires `bits` (alias_leaf step 1): returns flags with flags[v]
    = [bits == v]."""
    g = al.take(2)
    rows.append(np.array([[2, bits[0], g[1], 0], [1, g[0], 0, 0], [2, bits[0], g[0], 0]]))
    level = g
    for t in range(1, len(bits)):
        n = len(level)
        copies = al.take(n)
        _fan(rows, bits[t], copies)
        new = al.take(2 * n)
        rows.append(np.stack([np.full(n, 3), level, copies, new[n:]], 1))
        rows.append(np.stack([np.full(n, 2), level, new[:n], np.zeros(n, int)], 1))
        rows.append(np.stack([np.full(n, 2), new[n:], new[:n], np.zeros(n, int)], 1))
        level = new
    return level


def depth(gates, qubits):
    lev = [0] * qubits
    for kind, a, b, c in gates:
        if kind in (2, 5, CZC):
            m = max(lev[a], lev[b])
            lev[a] = m
            lev[b] = m
        elif kind == 3:
            m = max(lev[a], lev[b], lev[c]) + 1
            lev[a] = m
            lev[b] = m
            lev[c] = m
        elif kind == M.MBU:
            m = max(lev[a], lev[b], lev[c])
            lev[a] = m
            lev[b] = m
            lev[c] = m
    return max(lev) if qubits else 0


def packed(table, col_bits):
    """Packed data word per row: column c bit j at position shifts[c] + j (the forward leaf's
    order)."""
    tab = [list(r) for r in table]
    shifts = np.cumsum([0] + list(col_bits[:-1])).tolist()
    return [sum(int(r[c]) << shifts[c] for c in range(len(col_bits))) for r in tab], shifts


def build_unlookup(entry, table, col_bits):
    """Unlookup gates on the forward leaf's own address and output wires. Returns (gates, qubits,
    info)."""
    q = entry["params"]["bits"]
    address = np.asarray(entry["args"][0], dtype=np.int64)
    outs = [np.asarray(o, dtype=np.int64) for o in entry["outs"]]
    io = sorted({int(w) for reg in entry["args"] + entry["outs"] for w in reg})
    h = (q + 1) // 2
    lo_bits, hi_bits = address[: q - h], address[q - h : q]
    al = Alloc(max(io) + 1)
    rows = []
    F = decoder(rows, hi_bits, al)
    G = decoder(rows, lo_bits, al)
    compute = np.concatenate(rows).astype(np.int32)
    words, shifts = packed(table, col_bits)
    mx = [
        [MX, int(outs[c][j]), shifts[c] + j, 0]
        for c, wbits in enumerate(col_bits)
        for j in range(wbits)
    ]
    l_size = 1 << (q - h)
    czc = [[CZC, int(F[a >> (q - h)]), int(G[a & (l_size - 1)]), a] for a in range(1 << q)]
    gates = np.concatenate(
        [compute, np.asarray(mx, np.int32), np.asarray(czc, np.int32), compute[::-1]]
    )
    new, qn, st = M.transform(gates, al.next, io, passthrough=(4, 5, 6, MX, CZC))
    return (
        new,
        qn,
        dict(
            q=q,
            h=h,
            l=q - h,
            io=io,
            words=words,
            table=table,
            data_bits=sum(col_bits),
            stats=st,
            decoder_ccx=int((compute[:, 0] == 3).sum()),
        ),
    )


def lanes(gates, qubits, init, words, mx_draw, mbu_draw, full):
    """All-address lanes: kind 8 resets t and charges (-1)^(m t); kind 9 applies CZ(a, b) iff
    parity(m & T[row])."""
    st = [0] * qubits
    for w, v in init.items():
        st[w] = v
    m, sign, bad, par = 0, 0, 0, None
    for k, a, b, c in gates:
        if k == 1:
            st[a] ^= full
        elif k == 2:
            st[b] ^= st[a]
        elif k == 3:
            st[c] ^= st[a] & st[b]
        elif k == 5:
            sign ^= st[a] & st[b]
        elif k == MX:
            if mx_draw():
                m |= 1 << b
                sign ^= st[a]
            st[a] = 0
        elif k == CZC:
            if par is None:
                par = [bin(m & w).count("1") & 1 for w in words]
            if par[c]:
                sign ^= st[a] & st[b]
        elif k == M.MBU:
            ab = st[a] & st[b]
            bad += st[c] != ab
            if mbu_draw():
                sign ^= st[c] ^ ab
            st[c] = 0
    return st, sign, bad


def lane_int(bits):
    """Lane mask with bit a = bits[a]."""
    return int.from_bytes(
        np.packbits(np.asarray(bits, dtype=np.uint8), bitorder="little").tobytes(), "little"
    )


def target_rows(info):
    return info["table"]


def lane_proof(gates, qn, info, entry, col_bits, seed):
    q = info["q"]
    n = 1 << q
    full = (1 << n) - 1
    rng = random.Random(seed)
    address = entry["args"][0]
    init = {}
    idx = np.arange(n, dtype=np.int64)
    for t, w in enumerate(address):
        init[w] = lane_int((idx >> t) & 1) if t < q else rng.getrandbits(n)
    words = info["words"]
    tab = np.asarray(target_rows(info), dtype=object)
    for c, wbits in enumerate(col_bits):
        col = np.asarray([int(r) for r in tab[:, c]], dtype=object)
        for j in range(wbits):
            init[entry["outs"][c][j]] = lane_int(
                np.asarray([(int(v) >> j) & 1 for v in col], dtype=np.uint8)
            )
    modes = {"random": lambda: rng.getrandbits(1), "zeros": lambda: 0, "ones": lambda: 1}
    res = {}
    for mxm, mxd in modes.items():
        for mbm, mbd in modes.items():
            st, sign, bad = lanes(gates.tolist(), qn, init, words, mxd, mbd, full)
            addr_ok = all(st[w] == init[w] for w in address)
            others_zero = all(st[w] == 0 for w in range(qn) if w not in set(address))
            res[f"mx_{mxm}/mbu_{mbm}"] = ok = dict(
                phase_zero=sign == 0,
                address_kept=addr_ok,
                out_and_private_zero=others_zero,
                mbu_mismatch=bad,
            )
            ok["ok"] = bool(sign == 0 and addr_ok and others_zero and bad == 0)
    res["ok"] = all(v["ok"] for v in res.values())
    res["lanes"] = n
    return res


def lookup_table(target, entry):
    rows = target["tables"][entry["params"]["table"]]
    chk = entry.get("oracle_cost_check") or {}
    ncol = len(rows[0])
    if "data_bits" in chk and ncol == 1:
        col_bits = [chk["data_bits"]]
    else:
        col_bits = [max(int(r[c]) for r in rows).bit_length() for c in range(ncol)]
    return rows, col_bits


def financial(source, schedule, fwd_depth, fwd_ccx, inv_depth, inv_ccx):
    calls, d, c = source["forward_calls"], 0, 0
    for g in schedule["groups"]:
        ks = [calls[i]["leaf"] for i in g["call_indices"]]
        d += max(fwd_depth[k] for k in ks) + max(inv_depth[k] for k in ks)
        c += sum(fwd_ccx[k] + inv_ccx[k] for k in ks)
    return dict(toffoli_depth=d, ccx=c)


def main(asm_dir, out):
    sys.set_int_max_str_digits(0)
    asm_dir, out = Path(asm_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "unlookup").mkdir()
    target = json.loads((asm_dir / "target.json").read_text())
    source = json.loads((asm_dir / "source.json").read_text())
    schedule = json.loads((asm_dir / "schedule_capped.json").read_text())
    asm = json.loads((asm_dir / "step6_assemble.json").read_text())
    leaves = asm_dir / "leaves"
    meta = {k: json.loads((leaves / f"{k}.json").read_text()) for k in source["library_keys"]}
    fwd_depth = {
        k: int(M.depth(np.load(leaves / e["gate_file"]).tolist(), e["resources"]["qubits"]))
        for k, e in meta.items()
    }
    fwd_ccx = {k: int(e["resources"]["ccx"]) for k, e in meta.items()}
    inv_depth, inv_ccx = dict(fwd_depth), dict(fwd_ccx)
    report = {}
    for k, e in meta.items():
        if e["op"] != "lookup":
            continue
        rows, col_bits = lookup_table(target, e)
        gates, qn, info = build_unlookup(e, rows, col_bits)
        proof = M.static_check(gates, qn, info["io"], passthrough=(4, 5, 6, MX, CZC))
        assert proof["unproved_clean_wires"] == 0 and proof["mbu_proved"] == info["stats"]["mbu"], (
            proof
        )
        lanes_rep = [lane_proof(gates, qn, info, e, col_bits, s) for s in (31, 32)]
        assert all(x["ok"] for x in lanes_rep), lanes_rep
        assert qn <= e["resources"]["qubits"], (k, qn, e["resources"]["qubits"])
        d = int(depth(gates.tolist(), qn))
        ccx = int((gates[:, 0] == 3).sum())
        np.save(out / "unlookup" / f"{k}.npy", gates)
        entry = dict(
            key=k,
            forward_leaf=k,
            op="unlookup",
            params=e["params"],
            args=e["args"],
            outs=e["outs"],
            col_bits=col_bits,
            qubits=int(qn),
            ccx=ccx,
            toffoli_depth=d,
            mbu=int((gates[:, 0] == M.MBU).sum()),
            mx=int((gates[:, 0] == MX).sum()),
            czc=int((gates[:, 0] == CZC).sum()),
            h=info["h"],
            l=info["l"],
            sha256=hashlib.sha256((out / "unlookup" / f"{k}.npy").read_bytes()).hexdigest(),
            static=proof,
            lanes=lanes_rep,
            forward_ccx=fwd_ccx[k],
            forward_depth=fwd_depth[k],
            forward_qubits=int(e["resources"]["qubits"]),
        )
        (out / "unlookup" / f"{k}.json").write_text(json.dumps(entry, default=int))
        inv_depth[k], inv_ccx[k] = d, ccx
        report[k] = {
            x: entry[x]
            for x in (
                "params",
                "qubits",
                "ccx",
                "toffoli_depth",
                "forward_ccx",
                "forward_depth",
                "forward_qubits",
                "h",
                "l",
            )
        }
        print(json.dumps({k: report[k]}), flush=True)
    fin0 = financial(source, schedule, fwd_depth, fwd_ccx, fwd_depth, fwd_ccx)
    assert fin0 == {x: asm["financial"][x] for x in fin0}, (
        fin0,
        asm["financial"],
    )  # reproduces step 6
    fin = financial(source, schedule, fwd_depth, fwd_ccx, inv_depth, inv_ccx)
    extra_d = asm["iterate"]["toffoli_depth"] - asm["financial"]["toffoli_depth"]
    extra_c = asm["iterate"]["ccx"] - asm["financial"]["ccx"]
    it = dict(toffoli_depth=fin["toffoli_depth"] + extra_d, ccx=fin["ccx"] + extra_c)
    supply = 4 * it["ccx"] / 1e5
    d_eff = max(it["toffoli_depth"], supply)
    calls = {k: sum(1 for c in source["forward_calls"] if c["leaf"] == k) for k in report}
    res = dict(
        schema="oracle-cost-unlookup-v1",
        asm=str(asm_dir),
        unlookup_leaves=report,
        calls=calls,
        financial_step6=asm["financial"],
        financial=fin,
        iterate_step6=asm["iterate"],
        iterate=it,
        selector_reflection=dict(depth=extra_d, ccx=extra_c),
        supply_depth=supply,
        d_eff=d_eff,
        window_m=window_m(d_eff),
        m_step7=m_step7(d_eff),
        m_step7_step6=m_step7(max(asm["iterate"]["toffoli_depth"], asm["supply_depth"])),
        old_overhead=OVERHEAD_LAYERS,
    )
    (out / "unlookup.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "financial",
                    "iterate",
                    "supply_depth",
                    "d_eff",
                    "m_step7",
                    "m_step7_step6",
                )
            },
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
