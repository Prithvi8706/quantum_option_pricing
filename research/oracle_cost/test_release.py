"""Local regressions for the capped comparison. No financial scratch inputs required."""
import io
import itertools
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import numpy as np

from research.oracle_cost import combo_leaves, lever_bias, phase_oracle, react_price
from research.oracle_cost import release_check as check
from research.oracle_cost import step6_assemble, step6_mbu, tail_cuts, window_feedback
from research.oracle_cost.checked_reflection import checked_reflection


class ReleaseTests(unittest.TestCase):
    def test_failure(self):
        self.assertEqual(check.confidence()["total"], 0.01)
        with self.assertRaisesRegex(ValueError, "failure budget"):
            check.confidence(Fraction("0.0069"))

    def test_stored_prices(self):
        result = check.summary()
        self.assertEqual(result, check.read(check.LOCK / "candidate.json"))
        for name, off, charged, count in [("combo", 406, 671, 8421154), ("lock", 524, 873, 10343219)]:
            row = result[name]
            self.assertEqual(row["phase_ccx"], count)
            self.assertEqual(row["results"]["off"]["multi"]["historical_window"]["d"], off)
            self.assertEqual(row["results"]["all"]["multi"]["scalar_window"]["d"], charged)

    def test_width_and_array_binding(self):
        target = {"nodes": [{"op": "input", "params": {"bits": 4}}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reflection_mbu.npy"
            gates, _, _ = step6_assemble.reflection(11)
            np.save(path, gates)
            self.assertEqual(len(checked_reflection(tmp, target, 7)[2]), 12)
            with self.assertRaises(ValueError):
                checked_reflection(tmp, target, 6)
            gates[0, 1] ^= 1
            np.save(path, gates)
            with self.assertRaises(ValueError):
                checked_reflection(tmp, target, 7)

    def test_f300_flag_accounting(self):
        from copy import deepcopy

        from research.oracle_cost.price_fixed import leaf_models
        from research.oracle_cost.selector_ip import build_csa_selector_ip
        from research.oracle_cost.step5_selector import W, rows

        ref = check.read(check.LOCK / "f300/price_fixed.json")
        spec = check.read(check.LOCK / "f300/lock_m.json")["selector"]
        program, regs = build_csa_selector_ip(W, spec["yb"], spec["c"], spec["b"])
        io = sorted([*regs["value"], *regs["uniform"], regs["flag"]])
        gates, width, _ = step6_mbu.transform(
            np.asarray(rows(program), dtype=np.int32), program.qubits, io
        )
        depth, counts = leaf_models(gates.tolist(), width, io)
        fresh = dict(ref, selector={"depth": depth, "charged_all": counts})
        self.assertNotEqual(fresh["selector"], ref["selector"])
        with tempfile.TemporaryDirectory() as tmp:
            asm = Path(tmp)
            np.save(asm / "selector_mbu.npy", gates)
            check.verify_price_fixed("f300", asm, fresh, ref)
            with self.assertRaisesRegex(ValueError, "rebuilt selector"):
                check.verify_price_fixed("f300", asm, ref, ref)
            with self.assertRaisesRegex(ValueError, "archived selector"):
                check.verify_price_fixed("f300", asm, fresh, fresh)
            bad = deepcopy(fresh)
            bad["selector"]["charged_all"]["copies"] -= 1
            bad["selector"]["charged_all"]["other_cx"] += 1
            with self.assertRaisesRegex(ValueError, "rebuilt selector"):
                check.verify_price_fixed("f300", asm, bad, ref)
            gates[0, 1] ^= 1
            np.save(asm / "selector_mbu.npy", gates)
            with self.assertRaisesRegex(ValueError, "circuit mismatch"):
                check.verify_price_fixed("f300", asm, fresh, ref)

    def test_combo_price_fields_remain_exact(self):
        ref = check.read(check.LOCK / "combo/price_fixed.json")
        for field in ("schedules", "leaves", "best", "best_schedule_per_model", "reflection", "selector"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "fc price_fixed " + field):
                check.verify_price_fixed("fc", None, dict(ref, **{field: {}}), ref)

    def test_schedule_relocation(self):
        import hashlib
        import json

        from research.controlled_source_completion.compact_parallel_v7 import fingerprint

        def pair(root):
            lib = str(root / "leaves")
            source = dict(library=lib, library_workspace_relative=lib, calls=[1])
            return source, dict(source_fingerprint=fingerprint(source), groups=[1])

        archive = Path("/archived/build")
        pins = [hashlib.sha256(json.dumps(v).encode()).hexdigest() for v in pair(archive)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "leaves").mkdir()
            src, sch = pair(root)
            def verify(source, schedule):
                (root / "source.json").write_text(json.dumps(source))
                (root / "schedule_capped.json").write_text(json.dumps(schedule))
                with patch("builtins.print"):
                    check.verify_schedule_pair(root, archive, *pins)

            verify(src, sch)
            with self.assertRaisesRegex(ValueError, "wrong local source fingerprint"):
                verify(src, pair(archive)[1])
            with self.assertRaisesRegex(ValueError, "library binding"):
                verify(dict(src, library=str(root)), sch)
            changed = dict(src, calls=[2])
            with self.assertRaisesRegex(ValueError, "scratch hash mismatch"):
                verify(changed, dict(sch, source_fingerprint=fingerprint(changed)))
            with self.assertRaisesRegex(ValueError, "scratch hash mismatch"):
                verify(src, dict(sch, groups=[2]))

    def test_replay_row_contract(self):
        from copy import deepcopy

        ref = check.read(check.LOCK / "combo/replay8_wv4_s0.json")
        check.verify_replay_rows(ref, ref, "fc wv4_s0")
        for field, value in (
            ("seed", False), ("seed", 0.0), ("restored", "false"),
            ("circuit_equals_graph", 1), ("exp_words_match_direct", False),
            ("calls", {}), ("calls", dict(ref["rows"][0]["calls"], forward=6305.0)),
            ("calls", dict(ref["rows"][0]["calls"], inverse=1)),
        ):
            fresh = deepcopy(ref)
            fresh["rows"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                check.verify_replay_rows(fresh, ref, "fc wv4_s0")
        for override in (dict(all_ok="true"), dict(rows=ref["rows"][:-1]),
                         dict(rows=ref["rows"][::-1])):
            with self.assertRaises(ValueError):
                check.verify_replay_rows(dict(ref, **override), ref, "fc wv4_s0")

    def test_replay_identity(self):
        import json

        with tempfile.TemporaryDirectory() as tmp:
            s = Path(tmp).resolve()
            cr = s / "fc_cr"
            for folder in ("step_wtree_s0", "step_wv4_s0", "unlookup"):
                (cr / folder).mkdir(parents=True)
            replay = check.read(check.LOCK / "combo/replay8_wv4_s0.json")
            replay.update(step_dir=str(cr / "step_wv4_s0"), unlookup=str(cr / "unlookup"))
            path = s / "fc_wtree_s0.json"
            path.write_text(json.dumps(replay))
            with self.assertRaisesRegex(ValueError, "wrong step_dir"):
                check.verify_stage(s, "fc", "wtree_s0")
            replay.update(step_dir=str(cr / "step_wtree_s0"), unlookup=str(s / "f300_cr/unlookup"))
            path.write_text(json.dumps(replay))
            with self.assertRaisesRegex(ValueError, "wrong unlookup"):
                check.verify_stage(s, "fc", "wtree_s0")

    def test_bias_provenance(self):
        import json

        with tempfile.TemporaryDirectory() as tmp:
            s = Path(tmp).resolve()
            splice = s / "s4_l145d14/step4_splice.json"
            fold = s / "f300/fold.json"
            lever = s / "f300_bias_lever.json"
            splice.parent.mkdir()
            fold.parent.mkdir()
            fold.write_bytes((check.LOCK / "f300/fold.json").read_bytes())
            ref = check.LOCK / "step4_splice.json"
            splice.write_bytes(ref.read_bytes().replace(
                json.dumps(check.read(ref)["base"]).encode(), json.dumps(str(s / "s4_l14")).encode()
            ))
            lever.write_bytes((check.LOCK / "bias_lock_lever.json").read_bytes().replace(
                json.dumps(str(ref.relative_to(check.ROOT))).encode(), json.dumps(str(splice)).encode()
            ))
            paths = (splice, fold, check.TAIL.relative_to(check.ROOT), lever)
            hashes = {str(p): check.digest(check.ROOT / p) for p in paths}
            report = check.read(check.LOCK / "bias_lock.json")
            path = s / "f300_bias.json"

            def verify(values):
                path.write_text(json.dumps(dict(report, sha256=values)))
                check.verify_stage(s, "f300", "bias")

            verify(hashes)
            for bad in ({}, dict(hashes, extra="unexpected"),
                        {k: v for k, v in hashes.items() if k != str(lever)},
                        {**hashes, str(fold): "0" * 64}):
                with self.assertRaisesRegex(ValueError, "bias input hashes"):
                    verify(bad)
            lever.write_bytes(lever.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "bias input hashes"):
                verify(hashes)
            with self.assertRaisesRegex(ValueError, "differs from"):
                verify({**hashes, str(lever): check.digest(lever)})

    def test_floor_contract(self):
        base = check.read(check.LOCK / "step4_splice.json")["proofs"]
        combo = check.read(check.LOCK / "combo/step4_splice.json")["proofs"]
        self.assertEqual(lever_bias.floor_units(base), 2)
        self.assertEqual(lever_bias.floor_units(combo), 4)
        diff = lever_bias.envelope(combo)[0] - lever_bias.envelope(base)[0]
        self.assertEqual(diff, 2 * lever_bias.LN2_HI * lever_bias.A2A.EPS)
        key = "extra_floor_units_per_increment"
        del combo[key]
        with self.assertRaises(ValueError):
            lever_bias.envelope(combo)
        for value in (True, "2", 2.0, -2, 0, 1, 3):
            with self.assertRaises(ValueError):
                lever_bias.envelope(dict(combo, **{key: value}))

    def test_table_fingerprint(self):
        # The combination wrapper patches other modules at import. Isolate it.
        code = """
from research.oracle_cost.combo_run import _fingerprint
target = dict(nodes=[], outputs=[], tables={'lookup': [[7]]})
before = _fingerprint(target)
target['tables']['lookup'][0][0] += 1
if before == _fingerprint(target):
    raise ValueError('reused bounds after table mutation')
"""
        env = dict(os.environ, ORACLE_COST_COMBO_D="3792734573687734272", ORACLE_COST_SELECTOR_BUILD="ip")
        subprocess.run([sys.executable, "-c", code], env=env, cwd=check.ROOT, check=True)

    def test_live_scheduler_and_feedback(self):
        gates = [(2, 2, 0, 0), (3, 0, 1, 3), (7, 0, 1, 3), (2, 2, 0, 0)]
        args = (gates, 4, [1, 2], "copy", io.StringIO())
        d = react_price.all_reacts(*args)
        self.assertEqual((d["off"]["multi"], d["all"]["multi"]), (3, 4))
        with patch.object(react_price, "pinned", return_value={}):
            with self.assertRaises(AssertionError):
                react_price.all_reacts(*args)
        # Erasing a copy a=d during the wait transfers the correction to (d,b).
        for d, b, m in itertools.product(range(2), repeat=3):
            a = d
            self.assertEqual((a ^ d, (m*a*b) ^ (m*d*b)), (0, 0))
        for a, b, x, m in itertools.product(range(2), repeat=4):
            self.assertEqual(m*a*b, (m*(a ^ (b & x))*b) ^ (m*x*b))

    def test_timing(self):
        gates = np.array([(3, 0, 1, 2), (7, 0, 1, 2), (2, 0, 3, 0)], dtype=np.int32)
        self.assertEqual(window_feedback.scalar_depth(gates, 4, 0), step6_mbu.depth(gates, 4))
        self.assertEqual(window_feedback.scalar_depth(gates, 4, 1), 2)
        # Isolate the table wait. A fresh pair of CZC endpoints has no other dependency.
        rc = react_price.RC
        undo = [(3, 0, 1, 2), (rc.MX, 2, 0, 0), (rc.CZC, 3, 4, 0)]
        self.assertEqual([rc.free_depth(undo, 5, [0, 1, 3, 4], m) for m in rc.REACTS], [1, 1, 2])

    def test_barrier(self):
        cuts = check.read(check.LOCK / "f300/tail_cuts.json")
        self.assertEqual(cuts["info"]["H"], 140 << 40)
        self.assertEqual(sum(r["calls"] for r in cuts["topbit"]), 52)
        for entry in cuts["topbit"]:
            self.assertEqual(entry["constants_q40"], [140.0])
            p, args, outs = tail_cuts.build_topbit_lt(entry["w"], entry["k"])
            rows = [[((1120 << 40) + d) // 8, 140 << 40] for d in (-1, 0, 1)]
            report, _ = tail_cuts._check(p, args, outs, lambda ws: [int(ws[0] < ws[1])], rows, 1)
            self.assertTrue(report["ok"])
        for sign_count in (0, 1):
            self.assertTrue(tail_cuts.check_allflags(52, sign_count, 0, 1)[0]["ok"])

    def test_toy_tolerance(self):
        fresh = check.read(check.LOCK / "combo/phase_check.json")
        fresh["toy"]["max_abs_difference"] = 4.163336342344337e-16
        check.verify_phase(fresh)
        fresh["toy"]["max_abs_difference"] = 1e-9
        with self.assertRaisesRegex(ValueError, "toy residual"):
            check.verify_phase(fresh)

    def test_phase_boundaries(self):
        c, b, offset = 183459, 71, 3792734573687734272
        cap = ((1 << b) - 1) // c + 1
        p, regs = combo_leaves.fused_selector(72, c, b, offset)
        gates, (ctrl, alive, _), _ = phase_oracle.phase_gates_fused(p, regs)
        for z in (-1, 0, 1, cap - 1, cap, cap + 1):
            q, rem = divmod((41600 << 40) + z, 416)
            s, carry = combo_leaves.simulate("avg_rows", (416, 54), [q+1]*rem + [q]*(416-rem))
            self.assertEqual(s + carry - offset, z)
            for u in (0, (1 << b) - 1, c*z - 1, c*z):
                if 0 <= u < (1 << b):
                    for ctl, af in itertools.product(range(2), repeat=2):
                        v = phase_oracle.basis(regs["S"], s) | phase_oracle.basis(regs["C"], carry)
                        v |= phase_oracle.basis(regs["uniform"], u) | (ctl << ctrl) | (af << alive)
                        self.assertEqual(phase_oracle.run_signed(gates, v),
                                         (v, -1 if ctl and af and u < c*z else 1))


if __name__ == "__main__":
    unittest.main()
