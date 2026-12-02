"""Cross-check an explicit EMX excitation order with exported OA and GDS labels."""
from __future__ import print_function

import argparse
import json
import os
import re
import shlex
import struct


def layout_labels(path, top, depth):
    cells = {}
    cell = element = None
    with open(path, "rb") as stream:
        while True:
            header = stream.read(4)
            if len(header) != 4:
                raise ValueError("Missing or incomplete GDS ENDLIB")
            length, record, _dtype = struct.unpack(">HBB", header)
            if length < 4 or length % 2:
                raise ValueError("Invalid GDS record length")
            data = stream.read(length-4)
            if len(data) != length-4:
                raise ValueError("Truncated GDS record")
            if record == 4:  # ENDLIB
                break
            if record == 6:  # STRNAME
                cell = data.rstrip(b"\0").decode("ascii")
                if cell in cells:
                    raise ValueError("Duplicate GDS structure: " + cell)
                cells[cell] = (set(), set())
            elif record == 7:
                cell = None
            elif record in (10, 11, 12):  # SREF, AREF, TEXT
                element = record
            elif record == 17:
                element = None
            elif cell is not None and record == 18 and element in (10, 11):
                cells[cell][1].add(data.rstrip(b"\0").decode("ascii"))
            elif cell is not None and record == 25 and element == 12:
                cells[cell][0].add(data.rstrip(b"\0").decode("ascii"))
    labels, frontier, visited = set(), {top}, set()
    for _ in range(min(depth, len(cells))+1):
        children = set()
        for name in frontier:
            if name not in cells:
                raise ValueError("Missing GDS structure: " + name)
            text, refs = cells[name]
            labels.update(text)
            children.update(refs)
        visited.update(frontier)
        frontier = children - visited
        if not frontier:
            break
    return labels


def read_command(script):
    with open(script) as stream:
        lines = stream.read().replace("\\\n", " ").splitlines()
    candidates = []
    for line in lines:
        args = shlex.split(line, comments=True)
        if args and os.path.basename(args[0]) == "emx":
            candidates.append(args)
    if len(candidates) != 1:
        raise ValueError("Expected one literal EMX command in the script")
    return candidates[0]


def solver_ports(args):
    if len(args) < 4 or os.path.basename(args[0]) != "emx":
        raise ValueError("Expected emx GDS CELL PROCESS with explicit -p and -i options")
    labels, order, depth = {}, [], 0
    i = 4
    while i < len(args):
        flag = args[i]
        i += 1
        if flag not in ("-p", "-i", "-l"):
            continue
        if i == len(args):
            raise ValueError("Missing argument for " + flag)
        value = args[i]
        i += 1
        if flag == "-l":
            depth = int(value)
            if depth < 0:
                raise ValueError("Expected a non-negative label depth")
        elif flag == "-i":
            order.append(value)
        else:
            alias, sep, label = value.partition("=")
            if not sep or not alias or not label or alias in labels:
                raise ValueError("Invalid or duplicate -p assignment: " + value)
            labels[alias] = label
    if not order or len(order) != len(set(order)) or any(key not in labels for key in order):
        raise ValueError("Expected unique -i entries with matching -p assignments")
    return [labels[key] for key in order], depth


def verify(spec_path, argv=None):
    with open(str(spec_path)) as stream:
        spec = json.load(stream)
    base = os.path.dirname(os.path.abspath(str(spec_path)))
    def local(key):
        value = spec.get(key)
        if not isinstance(value, type(u"")) or not value:
            raise ValueError("Missing path for " + key)
        return os.path.join(base, value)

    if not isinstance(spec, dict):
        raise ValueError("Port specification must be an object")
    expected = spec.get("expected")
    if (not isinstance(expected, list) or not expected
            or not all(isinstance(p, type(u"")) and p for p in expected)
            or len(expected) != len(set(expected))):
        raise ValueError("expected must contain unique ordered port labels")
    executing = argv is not None
    if not executing:
        argv = read_command(local("emx_script"))
    order, depth = solver_ports(argv)
    gds = local("gds")
    if executing and (not os.path.isabs(argv[1]) or os.path.realpath(gds) != os.path.realpath(argv[1])):
        raise ValueError("port_check must inspect the actual absolute GDS input used by EMX")
    if os.path.basename(gds) != os.path.basename(argv[1]):
        raise ValueError("GDS filename differs from solver input")
    with open(local("oa_terminals")) as stream:
        oa = {line.strip() for line in stream if line.strip()}
    gds_labels = layout_labels(gds, argv[2], depth)
    errors = []
    if order != expected:
        errors.append("Solver excitation order differs from expected order")
    required = set(expected) | set(order)
    for source, names in (("OA", oa), ("GDS", gds_labels)):
        missing = sorted(required - names)
        if missing:
            errors.append("{} missing: {}".format(source, ", ".join(missing)))
    if "form" in spec:
        with open(local("form")) as stream:
            signals = re.findall(r'^\s*"Signals"\s+"([^"]*)"\s*$', stream.read(), re.M)
        if len(signals) != 1 or set(signals[0].split()) != required:
            errors.append("EMX form Signals differs from selected port labels")
    return dict(cell=argv[2], label_depth=depth, expected=expected, solver_order=order, problems=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec")
    try:
        result = verify(parser.parse_args().spec)
        print(json.dumps(result, indent=2))
        parser.exit(1 if result["problems"] else 0)
    except (IOError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
