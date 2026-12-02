import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath
import re
import shlex
import shutil
import subprocess
import uuid
from contextlib import ExitStack
from html import escape

from .analysis import analyze, winding_map


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare(spec_path, spec=None):
    if spec is None:
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    if not isinstance(spec, dict) or type(spec.get("version")) is not int or spec["version"] != 1:
        raise ValueError("Expected run spec version 1")
    winding_map(spec.get("ports"))
    importing = "source" in spec
    allowed = {"source"} if importing else {"command", "inputs", "result", "stdout_result", "stdin_input", "port_check", "layout", "ssh_host", "ssh_jump"}
    unknown = set(spec) - allowed - {"version", "ports"}
    if unknown:
        raise ValueError(f"Unknown or incompatible fields: {sorted(unknown)}")
    files = [spec["source"]] if importing else spec.get("inputs", [])
    if not isinstance(files, list) or not all(isinstance(x, str) and x for x in files):
        raise ValueError("Expected a list of input paths")
    paths = [(spec_path.parent / x).resolve() for x in files]
    for path in paths:
        if not path.is_file():
            raise ValueError(f"Missing input: {path}")
    if importing:
        if paths[0].suffix.lower() != ".s4p":
            raise ValueError("source must be a four-port .s4p file")
        return spec, paths, []
    args = spec.get("command")
    if not isinstance(args, list) or not args or not all(isinstance(x, str) and x for x in args):
        raise ValueError("command must be a non-empty argument array")
    if "layout" in spec:
        from .layout import SpiralPair
        layout = SpiralPair.from_dict(spec["layout"])
        if "{layout}" not in args or ("port_check" in spec):
            raise ValueError("Generated geometry requires a {layout} argument. OA port_check applies to imported layouts.")
        if Path(args[0]).stem == "emx" and args[1:3] != ["{layout}", layout.cell]:
            raise ValueError("EMX GDS argument and top cell must match the generated layout")
    elif "{layout}" in args:
        raise ValueError("Missing layout parameters")
    remote = "ssh_host" in spec
    jump = spec.get("ssh_jump", "")
    if "ssh_jump" in spec and (not remote or not isinstance(jump, str)
                               or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", jump)):
        raise ValueError("ssh_jump 需要有效的跳板别名及目标 ssh_host")
    if remote:
        host = spec["ssh_host"]
        if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
            raise ValueError("ssh_host 需要 SSH 配置中的主机别名")
        if ("layout" not in spec or paths or "stdin_input" in spec or "stdout_result" in spec
                or args[0] != "emx" or len(args) < 4 or not PurePosixPath(args[3]).is_absolute()
                or args[-2:] != ["-s", "{result}"]):
            raise ValueError("远端参数化仿真需要 emx、生成版图、远端工艺绝对路径及末尾的 -s {result}")
    exe = shutil.which("ssh" if remote else args[0])
    if not exe:
        raise ValueError("Executable unavailable: " + ("ssh" if remote else args[0]))
    result = spec.get("result")
    if (not isinstance(result, str) or Path(result).name != result
            or Path(result).suffix.lower() != ".s4p"):
        raise ValueError("result must be a local .s4p filename")
    if type(spec.get("stdout_result", False)) is not bool:
        raise ValueError("stdout_result must be boolean")
    if "stdin_input" in spec:
        index = spec["stdin_input"]
        if type(index) is not int or not 0 <= index < len(paths):
            raise ValueError("stdin_input must index a declared local input")
    replacements = {f"{{input{i}}}": str(p) for i, p in enumerate(paths)}
    replacements["{result}"] = result
    argv = [str(Path(exe).resolve())]
    for arg in args[1:]:
        if arg.startswith("{input") and arg.endswith("}") and arg not in replacements:
            raise ValueError(f"Unknown input placeholder: {arg}")
        argv.append(replacements.get(arg, arg))
    if remote:
        remote_args = ["emx", "layout.gds", *argv[2:]]
        script = ('set -eu; umask 077; cd "$(mktemp -d "${TMPDIR:-/tmp}/emxm.XXXXXXXX")"; '
                  'pwd >&2; cat > layout.gds; ' + shlex.join(remote_args) +
                  ' >&2; cat -- ' + shlex.quote(result))
        argv = [str(Path(exe).resolve()), "-T"]
        if jump:
            argv.extend(["-J", jump])
        argv.extend([host, "sh -c " + shlex.quote(script)])
    if "port_check" in spec:
        from .ports import verify
        if not isinstance(spec["port_check"], str):
            raise ValueError("port_check must be a path to a port specification")
        check_path = spec_path.parent / spec["port_check"]
        checked = verify(check_path, argv)
        if checked["problems"]:
            raise ValueError("; ".join(checked["problems"]))
        if len(checked["solver_order"]) != 4:
            raise ValueError("The transformer run requires exactly four selected ports")
    return spec, paths, argv


def report(metrics):
    samples = metrics["samples"]
    def cell(value):
        return "—" if value is None else f"{value:.7g}"
    headers = "".join(f"<th>{escape(key)}</th>" for key in samples[0])
    rows = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row.values()) + "</tr>"
                   for row in samples)
    return (f'<!doctype html><meta charset="utf-8"><title>Transformer report</title>'
            f'<style>body{{font:16px system-ui;margin:3vw}}th,td{{padding:.4em;text-align:right}}'
            f'tr:nth-child(even){{background:#eee}}</style><h1>Transformer report</h1>'
            f'<p>Ports [P+, P−, S+, S−] = {metrics["ports"]}. '
            f'Single-ended reference = {metrics["single_ended_reference_ohm"]:g} Ω.</p>'
            f'<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>')


def run(spec_path, root, spec=None):
    spec, inputs, argv = prepare(spec_path, spec)
    root.mkdir(parents=True, exist_ok=True)
    work = root / uuid.uuid4().hex
    work.mkdir(mode=0o700)
    status = dict(status="running", stage="inputs", run_id=work.name)
    manifest = work / "manifest.json"
    save(manifest, status)
    try:
        save(work / "spec.json", spec)
        status["inputs"] = [{"path": str(p), "sha256": file_hash(p)} for p in inputs]
        if "layout" in spec:
            from .layout import SpiralPair
            status["stage"] = "layout"
            gds = (work / "layout.gds").resolve()
            SpiralPair.from_dict(spec["layout"]).write_gds(gds)
            status["generated_gds"] = dict(path=gds.name, sha256=file_hash(gds))
            argv = [str(gds) if arg == "{layout}" else arg for arg in argv]
        result = work / spec.get("result", "imported.s4p")
        if argv:
            status.update(stage="solver", argv=argv)
            save(manifest, status)
            with ExitStack() as streams:
                log = streams.enter_context((work / "solver.log").open("wb"))
                stdin = None
                if "ssh_host" in spec:
                    stdin = streams.enter_context(gds.open("rb"))
                elif "stdin_input" in spec:
                    stdin = streams.enter_context(inputs[spec["stdin_input"]].open("rb"))
                if spec.get("stdout_result") or "ssh_host" in spec:
                    stdout = streams.enter_context(result.open("wb"))
                    stderr = log
                else:
                    stdout, stderr = log, subprocess.STDOUT
                proc = subprocess.run(argv, cwd=work, stdin=stdin, stdout=stdout, stderr=stderr)
            status["returncode"] = proc.returncode
            if proc.returncode:
                raise ValueError(f"Solver exited with {proc.returncode}; see solver.log")
        else:
            shutil.copyfile(inputs[0], result)
        status["stage"] = "analysis"
        if not result.is_file() or not result.stat().st_size:
            raise ValueError(f"Expected non-empty output {result.name}")
        status["result_sha256"] = file_hash(result)
        metrics = analyze(result, spec["ports"])
        save(work / "metrics.json", metrics)
        (work / "report.html").write_text(report(metrics), encoding="utf-8")
        status.update(status="succeeded", stage="complete")
    except (Exception, KeyboardInterrupt) as exc:
        status.update(status="failed", error=str(exc) or "Interrupted")
        raise ValueError(f"{work}: {status['stage']}: {status['error']}") from exc
    finally:
        save(manifest, status)
    return work
