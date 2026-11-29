import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

from emxm.analysis import analyze
from emxm.workflow import prepare, run


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
NETWORK = EXAMPLES / "synthetic.s4p"
PORTS = [1, 2, 3, 4]


class TransformerTest(unittest.TestCase):
    def test_coupled_rl_and_insertion_loss(self):
        rows = analyze(NETWORK, PORTS)["samples"]
        self.assertEqual(len(rows), 3)
        for row in rows:
            w = 2 * np.pi * row["f_Hz"] * 1e-9
            self.assertAlmostEqual(row["Lp_nH"], 2)
            self.assertAlmostEqual(row["Ls_nH"], 4)
            self.assertAlmostEqual(row["M21_nH"], 2)
            self.assertAlmostEqual(row["k21"], 1 / np.sqrt(2))
            self.assertAlmostEqual(row["Qp"], 2*w)
            self.assertAlmostEqual(row["Qs"], 2*w)
            mutual = 2j*w
            det = (101 + 2j*w) * (102 + 4j*w) - mutual**2
            self.assertAlmostEqual(row["ILdd21_dB"], -20*np.log10(abs(200*mutual/det)))

    def test_swap_secondary_polarity(self):
        row = analyze(NETWORK, [1, 2, 4, 3])["samples"][0]
        self.assertAlmostEqual(row["k21"], -1 / np.sqrt(2))
        self.assertAlmostEqual(row["Ls_nH"], 4)


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = self.root / "spec.json"
        self.runs = self.root / "runs"

    def configure(self, **options):
        self.spec.write_text(json.dumps(dict(version=1, ports=PORTS, **options)))

    def test_import_and_retry(self):
        self.configure(source=str(NETWORK))
        first = run(self.spec, self.runs)
        second = run(self.spec, self.runs)
        self.assertNotEqual(first, second)
        manifest = json.loads((second / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "succeeded")
        self.assertEqual(manifest["result_sha256"], manifest["inputs"][0]["sha256"])
        self.assertIn("ILdd21_dB", (second / "report.html").read_text(encoding="utf-8"))

    def test_file_backend(self):
        self.configure(command=[sys.executable, "-c", "import shutil,sys;shutil.copyfile(*sys.argv[1:])",
                                "{input0}", "{result}"], inputs=[str(NETWORK)], result="data.s4p")
        out = run(self.spec, self.runs)
        self.assertEqual((out / "data.s4p").read_bytes(), NETWORK.read_bytes())

    def test_stream_backend(self):
        self.configure(command=[sys.executable, "-c",
                                "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())"],
                       inputs=[str(NETWORK)], stdin_input=0, stdout_result=True, result="data.s4p")
        out = run(self.spec, self.runs)
        self.assertEqual((out / "data.s4p").read_bytes(), NETWORK.read_bytes())

    def test_solver_and_missing_output_failures(self):
        for exitcode in [8, 0]:
            self.configure(command=[sys.executable, "-c", f"print('diagnostic'); exit({exitcode})"],
                           result="out.s4p")
            with self.assertRaises(ValueError):
                run(self.spec, self.runs / str(exitcode))
            out, = (self.runs / str(exitcode)).iterdir()
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["status"], "failed")
            self.assertEqual(manifest["returncode"], exitcode)
            self.assertIn("diagnostic", (out / "solver.log").read_text())
            self.assertFalse((out / "report.html").exists())
            debug = subprocess.run([sys.executable, "-m", "emxm", "debug", str(out)],
                                   capture_output=True, text=True, check=True)
            self.assertIn("failed", debug.stdout)
            self.assertIn("diagnostic", debug.stdout)

    def test_invalid_ports(self):
        self.spec.write_text(json.dumps(dict(version=1, source=str(NETWORK), ports=[1, 2, 2, 4])))
        with self.assertRaisesRegex(ValueError, "ports"):
            prepare(self.spec)

    def test_cli(self):
        for action in ["doctor", "run"]:
            args = [sys.executable, "-m", "emxm", action, str(EXAMPLES / "synthetic.json")]
            if action == "run":
                args += ["--runs", str(self.runs)]
            subprocess.run(args, capture_output=True, check=True)
