"""Differential winding impedance from single-ended power-wave data."""
import numpy as np
import skrf


def winding_map(ports):
    if (not isinstance(ports, list) or len(ports) != 4
            or any(type(i) is not int for i in ports) or sorted(ports) != [1, 2, 3, 4]):
        raise ValueError("ports must list [primary+, primary-, secondary+, secondary-] using 1..4 once")
    return np.eye(4)[:, np.array(ports) - 1] @ np.array([[1, 0], [-1, 0], [0, 1], [0, -1]])


def analyze(path, ports):
    d = winding_map(ports)
    try:
        net = skrf.Network()
        net.read_touchstone(str(path))
    except Exception as exc:
        raise ValueError(f"Cannot read Touchstone file {path.name}: {exc}") from exc
    if net.nports != 4 or any(mode != "S" for mode in net.port_modes):
        raise ValueError("Expected four single-ended ports")
    if not len(net.f) or not np.isfinite(net.f).all() or np.any(net.f <= 0) or np.any(np.diff(net.f) <= 0):
        raise ValueError("Expected positive, strictly increasing frequencies")
    r = net.z0[0, 0]
    if not np.isfinite(r) or r.imag or r.real <= 0 or not np.allclose(net.z0, r):
        raise ValueError("Expected equal real positive reference impedances")
    if not np.isfinite(net.s).all():
        raise ValueError("S matrix contains non-finite values")

    rows = []
    for freq, s in zip(net.f, net.s):
        # Solve for unit differential winding currents. Common-mode voltages
        # can be indeterminate on floating structures. Accept those only if
        # every null vector cancels in the measured differential voltages.
        a = np.eye(4) - s
        b = d.T @ (np.eye(4) + s)
        inv = np.linalg.pinv(a, rcond=1e-12)
        if not (np.allclose(a @ inv @ d, d, atol=1e-8)
                and np.allclose(b @ inv @ a, b, atol=1e-8)):
            raise ValueError(f"Differential impedance is indeterminate at {freq:g} Hz")
        z = r.real * b @ inv @ d
        lp, ls = z.diagonal().imag / (2 * np.pi * freq)
        mutual = z[1, 0].imag / (2 * np.pi * freq)
        gain = abs((d.T @ s @ d)[1, 0] / 2)
        rows.append(dict(f_Hz=freq, Lp_nH=lp*1e9, Ls_nH=ls*1e9, M21_nH=mutual*1e9,
                         k21=mutual/np.sqrt(lp*ls) if min(lp, ls) > 0 else None,
                         Qp=z[0, 0].imag/z[0, 0].real if z[0, 0].real > 0 else None,
                         Qs=z[1, 1].imag/z[1, 1].real if z[1, 1].real > 0 else None,
                         ILdd21_dB=-20*np.log10(gain) if gain > 0 else None))
    return dict(ports=ports, single_ended_reference_ohm=float(r.real), samples=rows)
