"""Inventory literal nport and inductor instances in a generated Spectre deck."""
from __future__ import print_function

import argparse
import hashlib
import json
import os
import re


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def statements(path):
    parts = []
    start = 0
    with open(path, "r") as stream:
        for number, line in enumerate(stream, 1):
            line = line.strip()
            if not line or line.startswith(("//", "*")):
                continue
            if not parts:
                start = number
            if line.endswith("\\"):
                parts.append(line[:-1])
            else:
                yield start, " ".join(parts + [line])
                parts = []
    if parts:
        raise ValueError("Unfinished continuation at {}:{}".format(path, start))


def inventory(path, model_base=None):
    path = os.path.abspath(path)
    files, models, instances, includes, problems = [], {}, [], [], []
    decks = [path]
    for deck in decks:
        stamp = os.path.getmtime(deck)
        files.append(dict(path=deck, sha256=sha256(deck)))
        scope = None
        for line, stmt in statements(deck):
            inc = re.match(r'^include\s+"([^"]+)"', stmt, re.I)
            if inc:
                name = inc.group(1)
                includes.append(dict(deck=deck, line=line, target=name))
                if os.path.normpath(name) == "netlist":
                    design = os.path.join(os.path.dirname(deck), "netlist")
                    if design not in decks:
                        decks.append(design)
                continue
            sub = re.match(r"^subckt\s+(\S+)", stmt, re.I)
            if sub:
                scope = sub.group(1)
                continue
            if re.match(r"^ends\b", stmt, re.I):
                scope = None
                continue
            inst = re.match(r"^(\S+)\s*\(([^()]*)\)\s+(nport|inductor)\b(.*)", stmt, re.I)
            if not inst:
                continue
            name, nodes, kind, tail = inst.groups()
            nodes = nodes.replace("\\<", "<").replace("\\>", ">").split()
            item = dict(deck=deck, line=line, subckt=scope, instance=name, kind=kind.lower())
            instances.append(item)
            if item["kind"] == "inductor":
                item.update(nodes=nodes, parameters=tail.strip())
                continue
            item["ports"] = [dict(index=i//2+1, signal=nodes[i], reference=nodes[i+1])
                             for i in range(0, len(nodes)-1, 2)]
            ref = re.search(r'(?:^|\s)file\s*=\s*"([^"]+)"', tail, re.I)
            if not ref:
                problems.append("{}:{}: nport needs a literal file path".format(deck, line))
                continue
            source = os.path.abspath(os.path.join(model_base or os.path.dirname(deck), ref.group(1)))
            item["model"] = source
            ext = re.search(r"\.s(\d+)p$", source, re.I)
            if not nodes or len(nodes) % 2 or (ext and len(nodes) != 2*int(ext.group(1))):
                problems.append("{}:{}: terminal count disagrees with nport binding".format(deck, line))
            if source not in models:
                try:
                    size = os.path.getsize(source)
                    mtime = os.path.getmtime(source)
                    fingerprint = sha256(source)
                    if size != os.path.getsize(source) or mtime != os.path.getmtime(source):
                        raise ValueError("Model changed during inventory: {}".format(source))
                    models[source] = dict(sha256=fingerprint, size=size, mtime=mtime)
                except (OSError, IOError) as exc:
                    models[source] = dict(error=str(exc))
                    problems.append("Unreadable model: {}".format(source))
            if "mtime" in models[source]:
                item["model_newer_than_deck"] = models[source]["mtime"] > stamp
        if sha256(deck) != files[-1]["sha256"]:
            raise ValueError("Deck changed during inventory: {}".format(deck))
    return dict(decks=files, includes=includes, models=models, instances=instances, problems=problems)


def add_arguments(parser):
    parser.add_argument("deck", help="Generated design netlist or its input.scs")
    parser.add_argument("--model-base", help="Directory for relative nport file paths")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    args = parser.parse_args()
    result = inventory(args.deck, args.model_base)
    print(json.dumps(result, indent=2))
    parser.exit(1 if result["problems"] else 0)
