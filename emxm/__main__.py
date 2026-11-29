import argparse
import json
import os
from pathlib import Path
import sys

def main():
    os.environ.setdefault("SKRF_PLOT_ENV", "none")
    from .workflow import prepare, run

    parser = argparse.ArgumentParser(description="Run a solver or analyze an existing transformer network")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("doctor", "run"):
        cmd = commands.add_parser(name)
        cmd.add_argument("spec", type=Path)
        if name == "run":
            cmd.add_argument("--runs", type=Path, default=Path("runs"))
    debug = commands.add_parser("debug", help="Show the recorded stage, error and last solver messages")
    debug.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "debug":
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
            _, inputs, argv = prepare(args.spec)
            print(f"Validated {len(inputs)} local input(s). Backend: {argv[0] if argv else 'Touchstone import'}")
        else:
            print(run(args.spec, args.runs.resolve()))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
