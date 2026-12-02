"""Desktop workbench for local EMX specifications."""
import json
import os
from pathlib import Path
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from .editor import LABELS, SWEEP, apply_changes, builtin_reply, model_reply, parameters
from .layout import SpiralPair, new_spec


def read_document(spec):
    if not isinstance(spec, dict) or spec.get("version") != 1:
        raise ValueError("请选择 version 为 1 的运行 spec")
    if ("source" in spec) == ("command" in spec):
        raise ValueError("spec 需要一种输入方式：source 或 command")
    if "source" in spec and (not isinstance(spec["source"], str) or "layout" in spec):
        raise ValueError("Touchstone 导入需要文件路径")
    if "command" in spec and not (isinstance(spec["command"], list) and spec["command"] and
                                  all(isinstance(v, str) for v in spec["command"])):
        raise ValueError("command 应为参数数组")
    if not isinstance(spec.get("ports"), list) or any(type(p) is not int for p in spec["ports"]):
        raise ValueError("需要整数端口序号")
    if "inputs" in spec and (not isinstance(spec["inputs"], list)
                             or not all(isinstance(p, str) and p for p in spec["inputs"])):
        raise ValueError("inputs 需要文件路径数组")
    apply_changes(spec, {"ports": " ".join(map(str, spec["ports"]))})
    return spec


def rebase(spec, old, new):
    def move(value):
        if Path(value).is_absolute() or old == new:
            return value
        path = (old / value).resolve()
        try:
            return os.path.relpath(path, new)
        except ValueError:  # Different Windows volumes
            return str(path)
    result = dict(spec)
    for key in ("source", "port_check"):
        if key in result:
            result[key] = move(result[key])
    if "inputs" in result:
        result["inputs"] = [move(value) for value in result["inputs"]]
    return result


def replace_file(path, writer):
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=path.suffix)
    os.close(fd)
    tmp = Path(name)
    try:
        writer(tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class Workbench:
    def __init__(self, root, path=None):
        self.root = root
        self.path = path
        self.spec = read_document(json.loads(path.read_text(encoding="utf-8-sig"))) if path else new_spec()
        self.baseline = self.spec
        self.events = queue.Queue()
        self.busy = False
        self.pending = None
        self.history = []
        self.report_path = None
        self.status = tk.StringVar(value="就绪")
        self.fields = {}
        self.after_draw = None
        self.show_primary = tk.BooleanVar(value=True)
        self.show_secondary = tk.BooleanVar(value=True)
        root.title("EMX Manager · 设计工作台")
        root.geometry("1130x800")
        root.minsize(900, 680)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 9))
        style.configure("TFrame", background="#f1f4f6")
        style.configure("TLabel", background="#f1f4f6", foreground="#223443")
        style.configure("TButton", padding=(9, 5))
        style.configure("TNotebook", borderwidth=0, background="#e0e7eb")
        style.configure("TNotebook.Tab", background="#e0e7eb", foreground="#51626b")
        style.map("TNotebook.Tab", background=[("selected", "#fbfcfc")],
                  foreground=[("selected", "#123d42")])
        style.configure("TCheckbutton", background="#f1f4f6")
        style.configure("TLabelframe", background="#f1f4f6", bordercolor="#c5d0d6")
        style.configure("TLabelframe.Label", background="#f1f4f6", foreground="#284951")
        style.configure("Run.TButton", background="#006b63", foreground="white")
        style.map("Run.TButton", background=[("active", "#008274")])
        style.configure("TNotebook.Tab", padding=(12, 5))
        head = tk.Frame(root, bg="#142a39", padx=16, pady=9)
        head.pack(fill="x")
        tk.Label(head, text="EMX Manager", font=("Segoe UI", 17, "bold"), fg="white",
                 bg="#142a39").pack(side="left")
        self.filename = tk.Label(head, fg="#b8cdd4", bg="#142a39", padx=18)
        self.filename.pack(side="left")
        for title, action, styling in [("运行", self.run_job, "Run.TButton"), ("检查", self.check, "TButton"),
                                       ("保存", self.save, "TButton"), ("打开", self.open_file, "TButton")]:
            ttk.Button(head, text=title, command=action, style=styling).pack(side="right", padx=3)
        menu = tk.Menu(root)
        files = tk.Menu(menu, tearoff=False)
        for title, action in [("新建叠层变压器", self.new), ("导入 Touchstone…", self.import_network),
                              ("打开 spec…", self.open_file), ("保存", self.save),
                              ("另存为…", lambda: self.save(True)), ("导出 GDS…", self.export)]:
            files.add_command(label=title, command=action)
        menu.add_cascade(label="文件", menu=files)
        root.config(menu=menu)
        body = ttk.Frame(root, padding=10)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        self.controls = ttk.Notebook(body, width=305)
        self.controls.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        self.geo = ttk.Frame(self.controls, padding=9)
        self.sim_tab = ttk.Frame(self.controls)
        self.controls.add(self.geo, text="版图参数")
        self.controls.add(self.sim_tab, text="仿真配置")
        scroller = tk.Canvas(self.sim_tab, highlightthickness=0, width=270, bg="#f1f4f6")
        scroll = ttk.Scrollbar(self.sim_tab, command=scroller.yview)
        scroll.pack(side="right", fill="y")
        scroller.config(yscrollcommand=scroll.set)
        scroller.pack(fill="both", expand=True)
        self.sim = ttk.Frame(scroller, padding=8)
        embedded = scroller.create_window(0, 0, window=self.sim, anchor="nw")
        self.sim.bind("<Configure>", lambda _: scroller.configure(scrollregion=scroller.bbox("all")))
        scroller.bind("<Configure>", lambda e: scroller.itemconfigure(embedded, width=e.width))
        self.views = ttk.Notebook(body)
        self.views.grid(row=0, column=1, sticky="nsew")
        view = ttk.Frame(self.views)
        self.views.add(view, text="版图预览")
        tools = ttk.Frame(view, padding=5)
        tools.pack(fill="x")
        for title, var in [("初级 P", self.show_primary), ("次级 S", self.show_secondary)]:
            ttk.Checkbutton(tools, text=title, variable=var, command=self.draw).pack(side="left")
        ttk.Button(tools, text="导出 GDS…", command=self.export).pack(side="right")
        self.canvas = tk.Canvas(view, bg="#132532", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.redraw())
        result = ttk.Frame(self.views)
        self.views.add(result, text="运行结果")
        self.output = tk.Text(result, wrap="word", bg="#fbfcfc", font=("Consolas", 10),
                              padx=12, pady=10, state="disabled")
        self.output.pack(fill="both", expand=True)
        self.report_button = ttk.Button(result, text="打开 HTML 报告", state="disabled", command=self.report)
        self.report_button.pack(anchor="e", pady=5)
        assist = ttk.LabelFrame(root, text="参数助手", padding=(10, 4))
        assist.pack(fill="x", padx=10, pady=(0, 4))
        line = ttk.Frame(assist)
        line.pack(fill="x")
        self.engine = ttk.Combobox(line, state="readonly", values=["离线指令", "本机 Ollama"], width=12)
        self.engine.current(0)
        self.engine.pack(side="left")
        self.model = ttk.Entry(line, width=17)
        self.model.insert(0, "qwen3:8b")
        self.engine.bind("<<ComboboxSelected>>", lambda _: self.toggle_model())
        self.prompt = ttk.Entry(line)
        self.prompt.pack(side="left", expand=True, fill="x", padx=6)
        self.prompt.bind("<Return>", lambda _: self.ask())
        ttk.Button(line, text="发送", command=self.ask).pack(side="left")
        self.apply_button = ttk.Button(line, text="应用建议", command=self.accept, state="disabled")
        self.apply_button.pack(side="left", padx=4)
        self.chat = tk.Text(assist, height=3, wrap="word", bg="#fbfcfc", relief="flat", padx=5)
        self.chat.pack(fill="x", pady=(3, 0))
        self.set_text(self.chat, "例如：线宽改为 6 µm，次级匝数改为 2；也可以输入「显示参数」。")
        ttk.Label(root, textvariable=self.status, padding=(12, 3)).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", lambda _: self.save())
        self.populate()
        root.after(80, self.poll)

    @staticmethod
    def set_text(widget, value):
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", value)
        widget.config(state="disabled")

    def toggle_model(self):
        if self.engine.current() == 1:
            self.model.pack(side="left", after=self.engine, padx=4)
        else:
            self.model.pack_forget()

    def add_field(self, parent, label, key, value, unit=""):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label, width=11).pack(side="left")
        var = tk.StringVar(value=str(value))
        self.fields[key] = var
        ttk.Entry(row, textvariable=var, width=12).pack(side="left", expand=True, fill="x")
        ttk.Label(row, text=unit, width=4, anchor="e").pack(side="left")
        var.trace_add("write", lambda *_: self.redraw())

    def populate(self):
        self.pending = None
        self.apply_button.config(state="disabled")
        self.fields.clear()
        for panel in (self.geo, self.sim):
            for child in panel.winfo_children():
                child.destroy()
        values = parameters(self.spec)
        for key, value in values.items():
            unit = "µm" if key.endswith("_um") else "GHz" if key in SWEEP else ""
            panel = self.sim if key in SWEEP or key == "ports" else self.geo
            if key in ("primary_um", "primary_layer"):
                ttk.Label(panel, text="绕组尺寸" if key == "primary_um" else "GDS 层映射",
                          font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", pady=(8, 5))
            self.add_field(panel, LABELS[key], key, value, unit)
        if "layout" not in self.spec:
            ttk.Label(self.geo, text="此 spec 使用外部版图或已有 S 参数。", wraplength=265).pack(pady=12)
            self.controls.select(self.sim_tab)
        if "source" in self.spec:
            self.add_field(self.sim, "Touchstone", "source", self.spec["source"])
            ttk.Button(self.sim, text="选择 .s4p…", command=lambda: self.browse("source")).pack(anchor="e")
        else:
            args = self.spec["command"]
            if "layout" in self.spec:
                cell = SpiralPair.from_dict(self.spec["layout"]).cell
                self.add_field(self.sim, "顶层 cell", "cell", cell)
            native_design = (args[:2] == ["emx", "{layout}"] and len(args) >= 4
                             and (("ssh_host" in self.spec) or (len(self.spec.get("inputs", [])) == 1
                             and args[3] == "{input0}")))
            if native_design:
                self.add_field(self.sim, "SSH 主机", "ssh_host", self.spec.get("ssh_host", ""))
                self.add_field(self.sim, "跳板（可选）", "ssh_jump", self.spec.get("ssh_jump", ""))
                ttk.Label(self.sim, text="本机运行时留空；远端运行时填写 SSH 别名和服务器工艺绝对路径。",
                          wraplength=250).pack(anchor="w", pady=4)
                if "ssh_host" in self.spec:
                    self.add_field(self.sim, "远端工艺文件", "remote_proc", args[3])
            for i, name in enumerate(self.spec.get("inputs", [])):
                key = f"input{i}"
                label = "工艺文件" if len(args)>3 and args[3]=="{"+key+"}" and Path(args[0]).stem=="emx" else f"输入 {i}"
                self.add_field(self.sim, label, key, name)
                ttk.Button(self.sim, text="浏览…", command=lambda k=key: self.browse(k)).pack(anchor="e")
            self.add_field(self.sim, "结果文件", "result", self.spec.get("result", ""))
        ttk.Button(self.sim, text="编辑完整 spec…", command=self.raw_editor).pack(fill="x", pady=12)
        ttk.Label(self.sim, text="端口序号依次对应初级 +、−，次级 +、−。", wraplength=255).pack(anchor="w")
        self.redraw()

    def browse(self, key):
        value = filedialog.askopenfilename(parent=self.root)
        if value:
            self.fields[key].set(value)

    def draft(self):
        original = parameters(self.spec)
        edits = {k: v.get() for k, v in self.fields.items() if k in original and v.get() != str(original[k])}
        doc = apply_changes(self.spec, edits)
        if "source" in self.fields:
            doc["source"] = self.fields["source"].get()
        for i in range(len(doc.get("inputs", []))):
            doc["inputs"][i] = self.fields[f"input{i}"].get()
        if "result" in self.fields:
            doc["result"] = self.fields["result"].get()
        if "cell" in self.fields:
            cell = self.fields["cell"].get()
            if cell != SpiralPair.from_dict(doc["layout"]).cell:
                doc["layout"]["cell"] = cell
                SpiralPair.from_dict(doc["layout"])
                if Path(doc["command"][0]).stem == "emx" and len(doc["command"]) >= 3:
                    doc["command"][2] = cell
        if "ssh_host" in self.fields:
            host = self.fields["ssh_host"].get().strip()
            proc = (self.fields["remote_proc"].get() if "remote_proc" in self.fields
                    else self.fields["input0"].get())
            if host:
                doc["ssh_host"] = host
                doc["inputs"] = []
                doc["command"][3] = proc
                jump = self.fields["ssh_jump"].get().strip()
                if jump:
                    doc["ssh_jump"] = jump
                else:
                    doc.pop("ssh_jump", None)
            elif "ssh_host" in doc:
                del doc["ssh_host"]
                doc.pop("ssh_jump", None)
                doc["command"][3] = "{input0}"
                doc["inputs"] = [proc]
            elif self.fields["ssh_jump"].get().strip():
                raise ValueError("请先填写 SSH 主机")
        return doc

    def redraw(self):
        if self.after_draw:
            self.root.after_cancel(self.after_draw)
        self.after_draw = self.root.after_idle(self.draw)

    def draw(self):
        self.after_draw = None
        canvas = self.canvas
        canvas.delete("all")
        w, h = canvas.winfo_width(), canvas.winfo_height()
        for pos in range(0, w, 22):
            canvas.create_line(pos, 0, pos, h, fill="#203542")
        for pos in range(0, h, 22):
            canvas.create_line(0, pos, w, pos, fill="#203542")
        try:
            doc = self.draft()
            dirty = doc != self.baseline
            design = SpiralPair.from_dict(doc["layout"]) if "layout" in doc else None
            info = "当前输入为外部文件"
        except (ValueError, TypeError) as exc:
            dirty, design, info = True, None, str(exc)
        self.filename.config(text=("* " if dirty else "") + (self.path.name if self.path else "未命名 spec"))
        if not design or w < 100 or h < 100:
            canvas.create_text(w/2, h/2, text=info, fill="#c0d0d9", width=max(100, w-50))
            return
        left = min(-design.primary_um/2, design.offset_um-design.secondary_um/2)
        right = max(design.primary_um/2, design.offset_um+design.secondary_um/2)
        height = max(design.primary_um, design.secondary_um)
        scale = min((w-86)/(right-left), (h-96)/height)
        def xy(p):
            return w/2+(p[0]-(left+right)/2)*scale, h/2-p[1]*scale
        pin_marks = []
        for (layer, points, pins), color, visible in zip(design.windings(), ("#f0b86a", "#54c8b6"),
                                                        (self.show_primary.get(), self.show_secondary.get())):
            if visible:
                canvas.create_line(*[v for p in points for v in xy(p)], fill=color,
                                   width=max(1, scale*design.width_um), joinstyle="miter")
                pin_marks.extend(pins)
        for name, pt in pin_marks:
            x, y = xy(pt)
            canvas.create_oval(x-3, y-3, x+3, y+3, fill="white", outline="")
            canvas.create_rectangle(x+4, y+5, x+24, y+20, fill="#182d39", outline="")
            canvas.create_text(x+6, y+5, text=name, fill="white", anchor="nw")
        canvas.create_text(14, 14, anchor="nw", fill="#dce6ea", text=design.cell, font=("Consolas", 12))
        canvas.create_text(14, h-12, anchor="sw", fill="#b0c4ce",
                           text=f"P · GDS {design.primary_layer}     S · GDS {design.secondary_layer}     |     {right-left:g} × {height:g} µm")

    def guard(self, fn):
        try:
            return fn()
        except (ValueError, OSError, TypeError, ImportError, KeyError) as exc:
            self.status.set(str(exc))
            messagebox.showerror("EMX Manager", str(exc), parent=self.root)

    def discard(self):
        try:
            clean = self.draft() == self.baseline
        except ValueError:
            clean = False
        return clean or messagebox.askyesno("未保存的修改", "放弃当前未保存的修改？", parent=self.root)

    def load(self, spec, path):
        if self.busy:
            self.status.set("当前任务完成后可以切换工程")
            return
        read_document(spec)
        if self.discard():
            self.spec = self.baseline = spec
            self.path = path
            self.history.clear()
            self.report_path = None
            self.report_button.config(state="disabled")
            self.set_text(self.output, "")
            self.set_text(self.chat, "输入参数调整或问题。")
            self.populate()
            self.status.set("已载入")

    def new(self):
        self.load(new_spec(), None)
        self.controls.select(self.geo)

    def open_file(self):
        name = filedialog.askopenfilename(filetypes=[("运行 spec", "*.json")])
        if name:
            path = Path(name)
            self.guard(lambda: self.load(json.loads(path.read_text(encoding="utf-8-sig")), path))

    def import_network(self):
        name = filedialog.askopenfilename(filetypes=[("四端口 Touchstone", "*.s4p")])
        if name:
            self.load(dict(version=1, source=name, ports=[1, 2, 3, 4]), None)

    def context_path(self):
        return self.path or Path.cwd() / "untitled.json"

    def save(self, choose=False):
        def action():
            doc = self.draft()
            name = self.path
            if choose or not name:
                name = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("运行 spec", "*.json")])
            if name:
                target = Path(name)
                doc = rebase(doc, self.context_path().parent, target.parent)
                replace_file(target, lambda tmp: tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False)+"\n",
                                                                encoding="utf-8"))
                self.path, self.spec, self.baseline = target, doc, doc
                self.populate()
                self.status.set("已保存 " + str(target))
        self.guard(action)

    def raw_editor(self):
        def action():
            doc = self.draft()
            window = tk.Toplevel(self.root)
            window.title("编辑完整 spec")
            window.transient(self.root)
            editor = tk.Text(window, width=78, height=30, undo=True)
            editor.pack(expand=True, fill="both")
            editor.insert("1.0", json.dumps(doc, indent=2, ensure_ascii=False))
            def commit():
                self.spec = read_document(json.loads(editor.get("1.0", "end")))
                self.populate()
                window.destroy()
            ttk.Button(window, text="应用", command=lambda: self.guard(commit)).pack(anchor="e", padx=8, pady=5)
            window.grab_set()
        self.guard(action)

    def export(self):
        def action():
            doc = self.draft()
            if "layout" not in doc:
                raise ValueError("此 spec 没有参数化版图")
            design = SpiralPair.from_dict(doc["layout"])
            name = filedialog.asksaveasfilename(initialfile=design.cell+".gds", defaultextension=".gds")
            if name:
                replace_file(Path(name), design.write_gds)
                self.status.set("已导出 " + str(name))
        self.guard(action)

    def background(self, label, work, done):
        if self.busy:
            self.status.set("请等待当前任务完成")
            return
        self.busy = True
        self.status.set(label)
        def worker():
            try:
                self.events.put((done, work(), None))
            except Exception as exc:
                self.events.put((done, None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            done, value, error = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            if error is not None:
                self.status.set("失败：" + error)
                messagebox.showerror("EMX Manager", error, parent=self.root)
            else:
                self.guard(lambda: done(value))
        self.root.after(80, self.poll)

    def check(self):
        def action():
            from .workflow import prepare
            doc, path = self.draft(), self.context_path()
            def done(result):
                _, inputs, argv = result
                self.set_text(self.output, "检查通过\n\n" + "\n".join(map(str, inputs)) +
                              "\n\n" + json.dumps(argv or ["Touchstone import"], indent=2, ensure_ascii=False))
                self.status.set("检查通过")
                self.views.select(1)
            self.background("正在检查…", lambda: prepare(path, doc), done)
        self.guard(action)

    def run_job(self):
        def action():
            from .workflow import run
            doc, path = self.draft(), self.context_path()
            def done(folder):
                self.report_path = folder / "report.html"
                metrics = json.loads((folder/"metrics.json").read_text(encoding="utf-8"))
                first = metrics["samples"][0]
                self.set_text(self.output, f"运行完成 · {folder.name}\n{folder}\n\n"
                              f"{len(metrics['samples'])} 个频点 · 首个频点 {first['f_Hz']/1e9:g} GHz\n\n" +
                              "\n".join(f"{k:<15} {v:.6g}" if v is not None else f"{k:<15} —"
                                        for k, v in first.items() if k != "f_Hz"))
                self.report_button.config(state="normal")
                self.views.select(1)
                self.status.set("已完成 " + str(folder))
            self.background("正在运行当前 spec…", lambda: run(path, path.parent/"runs", doc), done)
        self.guard(action)

    def report(self):
        if self.report_path:
            webbrowser.open(self.report_path.resolve().as_uri())

    def ask(self):
        def action():
            if self.busy:
                self.status.set("请等待当前任务完成")
                return
            prompt, doc = self.prompt.get().strip(), self.draft()
            if not prompt:
                return
            self.pending = None
            self.apply_button.config(state="disabled")
            self.prompt.delete(0, "end")
            previous = list(self.history)
            def done(value):
                reply, changes = value
                self.history.extend([dict(role="user", content=prompt), dict(role="assistant", content=reply)])
                transcript = "你：" + prompt + "\n助手：" + reply
                if changes:
                    new = apply_changes(doc, changes)
                    before, after = parameters(doc), parameters(new)
                    transcript += "\n" + "   ·   ".join(f"{LABELS[k]} {before[k]} → {after[k]}" for k in changes)
                    self.pending = (doc, new)
                    self.apply_button.config(state="normal")
                self.chat.config(state="normal")
                self.chat.insert("end", "\n" + transcript)
                self.chat.see("end")
                self.chat.config(state="disabled")
                self.status.set("建议待应用" if changes else "已回复")
            if self.engine.current() == 1:
                model = self.model.get().strip()
                self.background("等待本机模型…", lambda: model_reply(doc, prompt, model, previous), done)
            else:
                done(builtin_reply(doc, prompt))
        self.guard(action)

    def accept(self):
        def action():
            if self.pending:
                before, after = self.pending
                if self.draft() != before:
                    raise ValueError("参数已变化，请重新发送这条请求")
                self.spec = after
                self.populate()
                self.status.set("已应用建议")
        self.guard(action)

    def close(self):
        if self.busy:
            self.status.set("当前任务正在运行，完成后可关闭窗口")
        elif self.discard():
            self.root.destroy()


def launch(path=None):
    root = tk.Tk()
    try:
        Workbench(root, Path(path).resolve() if path else None)
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
