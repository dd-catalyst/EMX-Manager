import argparse
import json
import os
from pathlib import Path
import sys

def main():
    os.environ.setdefault("SKRF_PLOT_ENV", "none")
    from .link import add_arguments, link_samples

    parser = argparse.ArgumentParser(description="Run a solver or analyze an existing transformer network")
    commands = parser.add_subparsers(dest="action", required=True)
    gui = commands.add_parser("gui", help="Open the desktop layout and simulation editor")
    gui.add_argument("spec", nargs="?", type=Path)
    for name in ("doctor", "run"):
        cmd = commands.add_parser(name)
        cmd.add_argument("spec", type=Path)
        if name == "run":
            cmd.add_argument("--runs", type=Path, default=Path("runs"))
    debug = commands.add_parser("debug", help="Show the recorded stage, error and last solver messages")
    debug.add_argument("directory", type=Path)
    link = commands.add_parser("link", help="Measure matched differential transmission, reflection and mode conversion")
    add_arguments(link)
    from .inventory import add_arguments as inventory_arguments
    inventory_arguments(commands.add_parser("inventory", help="Fingerprint models bound in a generated Spectre netlist"))
    commands.add_parser("ports", help="Check OA terminals, GDS labels and solver order").add_argument("spec")
    args = parser.parse_args()
    try:
        if args.action == "gui":
            try:
                from .gui import launch
            except ImportError as exc:
                raise ValueError("The GUI requires Python with Tk support") from exc
            launch(args.spec)
        elif args.action in ("inventory", "ports"):
            if args.action == "inventory":
                from .inventory import inventory
                result = inventory(args.deck, args.model_base)
            else:
                from .ports import verify
                result = verify(args.spec)
            print(json.dumps(result, indent=2))
            return int(bool(result["problems"]))
        elif args.action == "link":
            print(json.dumps(link_samples(args.network, args.ports, args.ghz), indent=2, allow_nan=False))
        elif args.action == "debug":
            from collections import deque
            status = json.loads((args.directory / "manifest.json").read_text(encoding="utf-8"))
            print(f"{status['status']} ({status['stage']})")
            if "error" in status:
                print(status["error"])
            log = args.directory / "solver.log"
            if log.is_file():
                with log.open(encoding="utf-8", errors="replace") as stream:
                    print("".join(deque(stream, maxlen=20)), end="")
        elif args.action == "doctor":
            from .workflow import prepare
            _, inputs, argv = prepare(args.spec)
            print(f"Validated {len(inputs)} local input(s). Backend: {argv[0] if argv else 'Touchstone import'}")
        else:
            from .workflow import run
            print(run(args.spec, args.runs.resolve()))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
