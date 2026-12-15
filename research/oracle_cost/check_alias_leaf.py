"""Exactness check for the step 3 select-swap alias lookup leaf (branch oracle-cost).

Component checks, each exhaustive over its own inputs:
  * decoder: for every high-address value, exactly the matching flag is 1;
  * load: the table rebuilt from the load CX gates (flag -> workspace bit) equals the alias table
    bit for bit;
  * swap network: for every low-address value, slot 0 ends holding the word that started in slot lo,
    and every
    other slot holds some other slot's word (a permutation).
End-to-end, sampled: edge and random addresses (high bits of the 72-bit address register set to junk
where the
compiled input contract allows only zeros is not tested; the compiled input is an 18-bit uniform
register),
dirty outputs (zero, all ones, random): outputs equal init XOR table row, every private wire is zero
and the
literal inverse restores the start state.
Run: python -m research.oracle_cost.check_alias_leaf <alias_law_dir> <out.json> [s_bits] [n_random]
"""

import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

from research.controlled_source_completion.primitives import run_gates
from research.oracle_cost.alias_leaf import build_select_swap_lookup
from research.oracle_cost.ledger import leaf_toffoli_depth


def load_table(law_dir):
    sys.set_int_max_str_digits(0)
    law = json.loads((Path(law_dir) / "alias_law.json").read_text())
    table = json.loads((Path(law_dir) / "alias_table.json").read_text())
    q, p = law["loader"]["q_bits"], law["loader"]["p_bits"]
    return law, table, q, (p, q, q)


def main(law_dir, out, s_bits=6, n_random=300):
    law, table, q, col_bits = load_table(law_dir)
    rep = check_lookup(table, q, int(s_bits), col_bits, int(n_random))
    rep["table_sha256"] = law["table_sha256"]
    rep["ok"] = True
    Path(out).write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep, indent=1))


def check_lookup(table, q, s_bits, col_bits, n_random=300):
    """Every check above for one select-swap lookup; raises AssertionError on any failure."""
    tab = np.asarray(table, dtype=np.int64)
    gates, qubits, args, outs, info = build_select_swap_lookup(table, q, s_bits, col_bits)
    m, k, b = info["m"], info["k"], info["b"]
    dec = gates[: info["decoder_len"]]
    load = gates[info["decoder_len"] : info["decoder_len"] + info["load_len"]]
    swap = gates[
        info["decoder_len"] + info["load_len"] : info["decoder_len"]
        + info["load_len"]
        + info["swap_len"]
    ]
    address, flags, work = args[0], info["flags"], info["work"]
    rep = dict(
        q_bits=q,
        s_bits=s_bits,
        m=m,
        k=k,
        data_bits=b,
        qubits=int(qubits),
        gates=int(len(gates)),
        ccx=int((gates[:, 0] == 3).sum()),
        cx=int((gates[:, 0] == 2).sum()),
    )
    # decoder, exhaustive
    for hv in range(1 << m):
        bits = np.zeros(qubits, np.uint8)
        for t in range(m):
            bits[address[q - m + t]] = (hv >> t) & 1
        run_gates(dec, bits, False)
        f = bits[flags]
        assert f.sum() == 1 and f[hv] == 1, f"decoder wrong at {hv}"
    rep["decoder_exhaustive"] = 1 << m
    # load, exhaustive table rebuild
    assert (load[:, 0] == 2).all()
    flag_pos = {int(w): i for i, w in enumerate(flags)}
    work_pos = {int(w): (j, beta) for j in range(k) for beta, w in enumerate(work[j])}
    rebuilt = np.zeros((1 << q, b), dtype=np.uint8)
    for _, a, t, _ in load.tolist():
        j, beta = work_pos[t]
        rebuilt[flag_pos[a] * k + j, beta] ^= 1
    shifts = np.cumsum([0] + list(col_bits[:-1]))
    want = np.zeros_like(rebuilt)
    for c, wbits in enumerate(col_bits):
        for j in range(wbits):
            want[:, shifts[c] + j] = (tab[:, c] >> j) & 1
    assert np.array_equal(rebuilt, want), "load does not reproduce the table"
    rep["load_rows_rebuilt"] = 1 << q
    # swap network, exhaustive over lo: give slot j the word j and follow it
    assert b >= s_bits
    for lo in range(k):
        bits = np.zeros(qubits, np.uint8)
        for t in range(s_bits):
            bits[address[t]] = (lo >> t) & 1
        for j in range(k):
            for t in range(s_bits):
                bits[work[j, t]] = (j >> t) & 1
        run_gates(swap, bits, False)
        got = [sum(int(bits[work[j, t]]) << t for t in range(s_bits)) for j in range(k)]
        assert got[0] == lo and sorted(got) == list(range(k)), f"swap network wrong at {lo}"
    rep["swap_exhaustive"] = k
    # end to end, sampled
    r = random.Random(20261205)
    mask = (1 << 72) - 1
    addrs = [0, 1, k - 1, k, (1 << q) - 1, (1 << q) - k, 1 << (q - 1)] + [
        r.getrandbits(q) for _ in range(n_random)
    ]
    occupied = set(address.tolist()) | {int(w) for o in outs for w in o}
    others = np.array([w for w in range(qubits) if w not in occupied])
    for i, a in enumerate(addrs):
        init = [[0, mask, r.getrandbits(72)][(i + c) % 3] for c in range(len(col_bits))]
        bits = np.zeros(qubits, np.uint8)
        for j in range(72):
            bits[address[j]] = (a >> j) & 1
            for c in range(len(col_bits)):
                bits[outs[c][j]] = (init[c] >> j) & 1
        start = bits.copy()
        run_gates(gates, bits, False)
        for c in range(len(col_bits)):
            got = sum(int(bits[w]) << j for j, w in enumerate(outs[c]))
            assert got == init[c] ^ int(tab[a, c]), f"output column {c} wrong at {a}"
        assert not bits[others].any(), f"dirty scratch at {a}"
        run_gates(gates, bits, True)
        assert np.array_equal(bits, start), f"inverse does not restore at {a}"
    rep["end_to_end_cases"] = len(addrs)
    rep["toffoli_depth"] = int(leaf_toffoli_depth(gates, qubits))
    rep["gate_sha256"] = hashlib.sha256(gates.tobytes()).hexdigest()
    return rep


if __name__ == "__main__":
    main(*sys.argv[1:])
