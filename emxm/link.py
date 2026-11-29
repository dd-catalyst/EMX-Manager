"""Streaming differential-link measurements from full-matrix Touchstone 1.x files.

The reader also runs with the standard library on older solver hosts.
"""
from __future__ import division, print_function

import argparse
import cmath
import json
import math
import re


def finite(value):
    return not (math.isnan(value) or math.isinf(value))


def wave_db(value):
    return 20 * math.log10(abs(value)) if value else None


def response(values, ports, count, representation, freq):
    ip, im, op, om = [p - 1 for p in ports]

    def entry(row, col):
        offset = 2 * (count * row + col)
        a, b = map(float, values[offset:offset + 2])
        if not (finite(a) and finite(b)):
            raise ValueError("Non-finite S parameter at {} Hz".format(freq))
        if representation == "ri":
            return complex(a, b)
        magnitude = a if representation == "ma" else 10 ** (a / 20)
        return cmath.rect(magnitude, math.radians(b))

    def driven(row):
        return (entry(row, ip) - entry(row, im)) / 2

    plus, minus = driven(op), driven(om)
    forward = plus - minus
    return dict(f_Hz=freq, Sdd21_dB=wave_db(forward), Sdd11_dB=wave_db(driven(ip)-driven(im)),
                Scd21_dB=wave_db(plus+minus),
                phase_dd21_deg=math.degrees(cmath.phase(forward)) if forward else None)


def link_samples(path, ports, frequencies_ghz):
    ext = re.search(r"\.s([1-9][0-9]*)p$", str(path), re.I)
    if not ext:
        raise ValueError("Expected a single-ended .sNp file")
    count = int(ext.group(1))
    if len(ports) != 4 or len(set(ports)) != 4 or any(p < 1 or p > count for p in ports):
        raise ValueError("Choose four distinct physical ports within the network")
    targets = [round(f * 1e9, 6) for f in frequencies_ghz]
    if not targets or any(not finite(f) or f < 0 for f in targets):
        raise ValueError("Specify non-negative finite sample frequencies")
    wanted = set(targets)
    samples = {}
    units = {"hz": 1, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}
    header = None
    remaining = 0
    previous = -1
    with open(str(path), "r") as stream:
        for line in stream:
            line = line.partition("!")[0].strip()
            if not line:
                continue
            if line.startswith("#"):
                options = line[1:].lower().split()
                if (header or len(options) != 5 or options[0] not in units or options[1] != "s"
                        or options[2] not in ("ri", "ma", "db") or options[3] != "r"):
                    raise ValueError("Expected one explicit Touchstone 1.x '# unit S RI/MA/DB R ohms' header")
                scale, representation, ref = units[options[0]], options[2], float(options[4])
                if not finite(ref) or ref <= 0:
                    raise ValueError("Expected a positive real reference impedance")
                header = True
                continue
            if not header or line.startswith("["):
                raise ValueError("Expected full-matrix Touchstone 1.x S parameters")
            tokens = line.split()
            if remaining == 0:
                freq = float(tokens.pop(0)) * scale
                if not finite(freq) or freq < 0 or freq <= previous:
                    raise ValueError("Frequencies must be increasing and non-negative")
                previous = freq
                key = round(freq, 6)
                selected = key in wanted
                values = []
                remaining = 2 * count * count
            remaining -= len(tokens)
            if remaining < 0:
                raise ValueError("Too many entries in a frequency record")
            if selected:
                values.extend(tokens)
                if remaining == 0:
                    samples[key] = response(values, ports, count, representation, freq)
    if remaining:
        raise ValueError("Truncated frequency record")
    missing = sorted(wanted.difference(samples))
    if missing:
        raise ValueError("No sample at {} Hz".format(missing))
    return dict(port_count=count, ports=ports, single_ended_reference_ohm=ref,
                samples=[samples[f] for f in targets])


def add_arguments(parser):
    parser.add_argument("network")
    parser.add_argument("--ports", type=int, nargs=4, metavar=("IN+", "IN-", "OUT+", "OUT-"), required=True)
    parser.add_argument("--ghz", type=float, nargs="+", required=True, help="Exact sample frequencies in GHz")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    args = parser.parse_args()
    try:
        print(json.dumps(link_samples(args.network, args.ports, args.ghz), indent=2, allow_nan=False))
    except (IOError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
