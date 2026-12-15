import sys; sys.path.insert(0, sys.argv[1])
from research.oracle_cost import copy_leaves as CL, copy_charged as CC, copy_redesign as CR
for w in (24, 22, 20, 18, 17, 16, 15):
    pn, args, outs = CL.build_narrow_lt_ip(w)
    g = CR.plain(pn)
    io = sorted({int(x) for a in args for x in a})
    d, _ = CC.all_modes(g, int(pn.qubits), io)
    print(w, d, flush=True)
