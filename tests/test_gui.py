import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "desktop display required")
class WindowTest(unittest.TestCase):
    def test_edit_export_reopen_and_run(self):
        import tkinter as tk
        import gdstk
        from emxm.gui import Workbench

        root = tk.Tk()
        self.addCleanup(root.destroy)
        app = Workbench(root)
        root.update()
        with tempfile.TemporaryDirectory() as temp, patch("emxm.gui.messagebox.showerror") as errors:
            base = Path(temp)
            app.prompt.insert(0, "线宽改为 6 µm，次级匝数设为 2")
            app.ask()
            self.assertEqual(app.draft()["layout"]["width_um"], 5)
            app.accept()
            root.update()
            self.assertEqual(app.fields["width_um"].get(), "6.0")
            self.assertTrue(app.canvas.find_all())
            path = base/"design.json"
            with patch("emxm.gui.filedialog.asksaveasfilename", return_value=str(path)):
                app.save()
            with patch("emxm.gui.filedialog.askopenfilename", return_value=str(path)):
                app.open_file()
            self.assertEqual(app.draft()["layout"]["secondary_turns"], 2)
            gds = base/"design.gds"
            with patch("emxm.gui.filedialog.asksaveasfilename", return_value=str(gds)):
                app.export()
            self.assertEqual(len(gdstk.read_gds(str(gds)).top_level()[0].labels), 4)
            source = Path(__file__).resolve().parents[1]/"examples"/"synthetic.s4p"
            job = base/"import.json"
            spec = dict(version=1, source=str(source), ports=[1, 2, 3, 4])
            job.write_text(json.dumps(spec))
            app.load(spec, job)
            app.run_job()
            deadline = time.monotonic()+30
            while app.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(.02)
            self.assertFalse(app.busy)
            self.assertTrue(app.report_path.is_file())
            errors.assert_not_called()
