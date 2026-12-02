import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import gdstk

from emxm.editor import apply_changes, builtin_reply, model_reply
from emxm.layout import new_spec, SpiralPair
from emxm.workflow import prepare, run


class DesignTest(unittest.TestCase):
    def test_natural_language_edit_is_atomic(self):
        spec = new_spec()
        reply, changes = builtin_reply(spec, "把线宽改为 6 微米，然后次级匝数设为 2")
        result = apply_changes(spec, changes)
        self.assertTrue(reply)
        self.assertEqual(result["layout"]["width_um"], 6)
        self.assertEqual(result["layout"]["secondary_turns"], 2)
        self.assertEqual(spec["layout"]["width_um"], 5)
        with self.assertRaises(ValueError):
            builtin_reply(spec, "线宽改为 500 µm")
        with self.assertRaises(ValueError):
            builtin_reply(spec, "线宽改为 5 nm")
        self.assertFalse(builtin_reply(spec, "显示参数")[1])
        _, changes = builtin_reply(spec, "扫频从 2 到 8 GHz，并且反接次级")
        result = apply_changes(spec, changes)
        self.assertEqual(result["ports"], [1, 2, 4, 3])
        pos = result["command"].index("--sweep")
        self.assertEqual(list(map(float, result["command"][pos+1:pos+3])), [2e9, 8e9])

    def test_model_proposal_only_changes_known_fields(self):
        with patch("emxm.editor.http.client.HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            for field in ("gap_um", "command"):
                content = dict(reply="提议", changes=[dict(field=field, value="4")])
                response.read.return_value = json.dumps(dict(message=dict(content=json.dumps(content)))).encode()
                if field == "command":
                    with self.assertRaises(ValueError):
                        model_reply(new_spec(), "调整间距", "local", [])
                else:
                    _, changes = model_reply(new_spec(), "调整间距", "local", [])
                    self.assertEqual(changes, {"gap_um": "4"})
            request = client.return_value.request.call_args.args
            sent = json.loads(request[2])
            self.assertNotIn("stack.proc", json.dumps(sent))
            self.assertEqual(request[1], "/api/chat")

    def test_generated_layout_is_the_solver_input(self):
        fixture = Path(__file__).resolve().parents[1] / "examples" / "synthetic.s4p"
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            spec = apply_changes(new_spec(), {"width_um": 6, "offset_um": 12})
            spec["inputs"] = [str(fixture)]
            spec["command"] = [sys.executable, "-c",
                               "import pathlib,sys,shutil; assert pathlib.Path(sys.argv[1]).is_file(); "
                               "shutil.copyfile(sys.argv[2],sys.argv[3])", "{layout}", "{input0}", "{result}"]
            folder = run(base/"unsaved.json", base/"runs", spec)
            cell, = gdstk.read_gds(str(folder/"layout.gds")).top_level()
            self.assertEqual({p.layer for p in cell.polygons}, {1, 2})
            self.assertEqual({label.text for label in cell.labels}, {"P1", "P2", "S1", "S2"})
            self.assertEqual(cell.name, spec["layout"]["cell"])
            manifest = json.loads((folder/"manifest.json").read_text())
            self.assertTrue(Path(manifest["argv"][3]).samefile(folder/"layout.gds"))
            self.assertEqual(len(manifest["generated_gds"]["sha256"]), 64)
            self.assertTrue((folder/"report.html").exists())
            self.assertEqual(json.loads((folder/"spec.json").read_text()), spec)

    def test_invalid_design(self):
        for kwargs in (dict(primary_layer=2), dict(primary_turns=4.1), dict(gap_um=math.nan),
                       dict(cell="bad/cell"), dict(primary_um=1), dict(secondary_turns=64)):
            with self.assertRaises(ValueError):
                SpiralPair(**kwargs)

    def test_remote_layout_uses_ssh_and_quotes_remote_paths(self):
        spec = new_spec()
        spec.update(ssh_host="eda", ssh_jump="gateway", inputs=[])
        spec["command"][3] = "/demo stack/example.proc"
        with patch("shutil.which", return_value="/tools/ssh"):
            _, paths, argv = prepare(Path("job.json"), spec)
            self.assertEqual(paths, [])
            self.assertEqual(argv[1:5], ["-T", "-J", "gateway", "eda"])
            import shlex
            script = shlex.split(argv[-1])[2]
            self.assertIn("'/demo stack/example.proc'", script)
            self.assertIn("cat > layout.gds", script)
            self.assertIn("emx layout.gds transformer", script)
            self.assertNotIn("{layout}", script)
            spec["ssh_host"] = "-unknown"
            with self.assertRaisesRegex(ValueError, "ssh_host"):
                prepare(Path("job.json"), spec)
