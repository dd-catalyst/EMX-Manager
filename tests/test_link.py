import math
from pathlib import Path
import tempfile
import unittest

from emxm.link import link_samples


class LinkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.s6p"

    def fixture(self, representation):
        # Six-port, nonreciprocal fixture. Drive ports 4+ and 1-;
        # observe 6+ and 2-. Different leg gains create mode conversion.
        rows = []
        for i in range(6):
            line = []
            for j in range(6):
                value = {(5, 3): 0.8, (1, 0): 0.4}.get((i, j), 0.0001)
                if representation == "DB":
                    value = 20 * math.log10(value)
                line.extend([str(value), "0"])
            rows.append(" ".join(line))
        matrix = "\n".join(rows)
        self.path.write_text(f"# GHz S {representation} R 50\n0 {matrix}\n32 {matrix}\n")

    def test_nonadjacent_pairs_dc_and_mode_conversion(self):
        for fmt in ("RI", "MA", "DB"):
            self.fixture(fmt)
            data = link_samples(self.path, [4, 1, 6, 2], [32, 0])
            self.assertEqual(data["port_count"], 6)
            self.assertEqual([s["f_Hz"] for s in data["samples"]], [32e9, 0])
            for s in data["samples"]:
                self.assertAlmostEqual(s["Sdd21_dB"], 20 * math.log10(0.5999))
                self.assertAlmostEqual(s["Scd21_dB"], 20 * math.log10(0.2))
                self.assertIsNone(s["Sdd11_dB"])
                self.assertAlmostEqual(s["phase_dd21_deg"], 0)
            reversed_row = link_samples(self.path, [4, 1, 2, 6], [32])["samples"][0]
            self.assertAlmostEqual(abs(reversed_row["phase_dd21_deg"]), 180)

    def test_invalid_requests_and_truncated_data(self):
        self.fixture("RI")
        with self.assertRaisesRegex(ValueError, "distinct"):
            link_samples(self.path, [1, 2, 2, 4], [0])
        with self.assertRaisesRegex(ValueError, "No sample"):
            link_samples(self.path, [1, 2, 3, 4], [31.99])
        with self.path.open("a") as out:
            out.write("40 0 0\n")
        with self.assertRaisesRegex(ValueError, "Truncated"):
            link_samples(self.path, [1, 2, 3, 4], [0])
