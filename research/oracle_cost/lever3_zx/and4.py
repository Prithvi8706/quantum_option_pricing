"""Check a 4-T temporary AND (Gidney 2018 style) into a fresh |0> target, exactly, on all 4
inputs."""

import numpy as np
import itertools


def apply(state, gate, n):
    st = state.reshape([2] * n)
    name, *q = gate
    if name == "cx":
        c, t = q
        st = st.copy()
        idx = [slice(None)] * n
        idx[c] = 1
        sub = st[tuple(idx)]
        ax = t - (1 if t > c else 0)
        st[tuple(idx)] = np.flip(sub, axis=ax)
        return st.reshape(-1)
    m = {
        "h": np.array([[1, 1], [1, -1]]) / np.sqrt(2),
        "t": np.diag([1, np.exp(1j * np.pi / 4)]),
        "tdg": np.diag([1, np.exp(-1j * np.pi / 4)]),
        "s": np.diag([1, 1j]),
        "sdg": np.diag([1, -1j]),
    }[name]
    st = np.moveaxis(np.tensordot(m, st, axes=([1], [q[0]])), 0, q[0])
    return st.reshape(-1)


AND = [
    ("h", 2),
    ("t", 2),
    ("cx", 0, 2),
    ("cx", 1, 2),
    ("cx", 2, 0),
    ("cx", 2, 1),
    ("tdg", 0),
    ("tdg", 1),
    ("t", 2),
    ("cx", 2, 0),
    ("cx", 2, 1),
    ("h", 2),
    ("s", 2),
]


def run(circ, a, b):
    s = np.zeros(8, complex)
    s[(a << 2) | (b << 1)] = 1
    for g in circ:
        s = apply(s, g, 3)
    return s


outs = {}
for a, b in itertools.product((0, 1), (0, 1)):
    s = run(AND, a, b)
    k = int(np.argmax(abs(s)))
    outs[(a, b)] = (k, s[k])
print(outs)
ok = all(
    outs[(a, b)][0] == (a << 2) | (b << 1) | (a & b) and abs(abs(outs[(a, b)][1]) - 1) < 1e-12
    for a, b in outs
)
ph = {k: np.angle(v[1]) for k, v in outs.items()}
print("maps to |a,b,ab>:", ok, "phases", ph)
