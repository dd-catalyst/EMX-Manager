import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from emxm.inventory import inventory
from emxm.ports import verify
from emxm.workflow import run


def record(kind, payload=b"", dtype=0):
    payload += b"\0" * (len(payload) % 2)
    return struct.pack(">HBB", len(payload)+4, kind, dtype) + payload


def structure(name, labels, children=()):
    records = [record(5, bytes(24), 2), record(6, name.encode(), 6)]
    for label in labels:
        records.extend([record(12), record(25, label.encode(), 6), record(17)])
    for child in children:
        records.extend([record(10), record(18, child.encode(), 6), record(17)])
    return b"".join(records + [record(7)])


class PreflightTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_run_inventory_follows_design_and_records_binding_and_hash(self):
        model = self.base / "unit network.s2p"
        model.write_bytes(b"synthetic")
        deck = self.base / "netlist"
        deck.write_text('subckt block i o\nX0 (i ref o ref) nport ' + chr(92) +
                        '\n file="unit network.s2p"\nL0 (i o) inductor l=20p r=1\nends block\n')
        root = self.base / "input.scs"
        root.write_text('include "stack.scs" section=typ\ninclude "netlist"\n')
        result = inventory(root)
        self.assertFalse(result["problems"])
        self.assertEqual(len(result["decks"]), 2)
        self.assertEqual(result["models"][str(model)]["sha256"], hashlib.sha256(b"synthetic").hexdigest())
        item, coil = result["instances"]
        self.assertEqual((item["line"], item["subckt"]), (2, "block"))
        self.assertEqual(item["ports"][1], dict(index=2, signal="o", reference="ref"))
        self.assertEqual(coil["parameters"], "l=20p r=1")
        model.unlink()
        self.assertTrue(inventory(root)["problems"])

    def test_inventory_cli_fails_on_wrong_node_count(self):
        deck = self.base / "netlist"
        deck.write_text('N1 (i ref o) nport file="absent.s4p"\n')
        output = subprocess.run([sys.executable, "-m", "emxm", "inventory", str(deck)],
                                capture_output=True, text=True)
        self.assertEqual(output.returncode, 1)
        self.assertEqual(len(json.loads(output.stdout)["problems"]), 2)

    def test_layout_scope_and_native_run_gate(self):
        gds = self.base / "toy.gds"
        gds.write_bytes(structure("top", ["A", "C", "D"], ["part"]) +
                        structure("part", ["B"]) + structure("other", ["X"]) + record(4))
        script = self.base / "solve.sh"
        args = ["emx", str(gds), "top", "local.proc"]
        for p in "ABCD":
            args.extend(["-p", "port"+p+"="+p, "-i", "port"+p])
        script.write_text("emx toy.gds top local.proc " + " ".join(args[4:]) + " -l 1\n")
        oa = self.base / "terminals.txt"
        oa.write_text("A\nB\nC\nD\n")
        spec = self.base / "ports.json"
        spec.write_text(json.dumps(dict(gds=gds.name, oa_terminals=oa.name,
                                        expected=list("ABCD"), emx_script=script.name)))
        self.assertFalse(verify(spec)["problems"])
        self.assertIn("GDS missing: B", verify(spec, args)["problems"])
        bad = dict(json.loads(spec.read_text()), expected=list("ACBX"))
        spec.write_text(json.dumps(bad))
        self.assertEqual(len(verify(spec)["problems"]), 3)
        task = self.base / "job.json"
        task.write_text(json.dumps(dict(version=1, command=args, ports=[1, 2, 3, 4],
                                        result="result.s4p", port_check=spec.name)))
        with patch("shutil.which", return_value="/fake/emx"), patch("subprocess.run") as solver:
            with self.assertRaisesRegex(ValueError, "excitation order"):
                run(task, self.base / "runs")
            solver.assert_not_called()
        gds.write_bytes(b"\0\x10\x06")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            verify(spec)
