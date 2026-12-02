"""Technology-independent stacked square spirals. Dimensions are in micrometres."""
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import re


@dataclass(frozen=True)
class SpiralPair:
    cell: str = "transformer"
    primary_um: float = 160
    secondary_um: float = 136
    width_um: float = 5
    gap_um: float = 3
    primary_turns: int = 3
    secondary_turns: int = 3
    offset_um: float = 0
    primary_layer: int = 1
    secondary_layer: int = 2
    datatype: int = 0
    texttype: int = 0

    def __post_init__(self):
        if not isinstance(self.cell, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", self.cell):
            raise ValueError("Cell 名称须为 1–32 位字母、数字或下划线，以字母或下划线开头")
        for key, value in asdict(self).items():
            if key.endswith("_um"):
                if type(value) not in (float, int) or not math.isfinite(value) or abs(value) > 1e5:
                    raise ValueError(f"{key} 必须是有效的微米数值")
                if key != "offset_um" and value < 0.01:
                    raise ValueError(f"{key} 必须至少为 0.01 µm")
            elif key.endswith("_turns"):
                if type(value) is not int or not 1 <= value <= 64:
                    raise ValueError("匝数须为 1–64 的整数")
            elif key != "cell" and (type(value) is not int or not 0 <= value <= 32767):
                raise ValueError("GDS 层号与类型须为 0–32767 的整数")
        if self.primary_layer == self.secondary_layer:
            raise ValueError("叠层绕组需要两个不同的导体层")
        for size, turns in [(self.primary_um, self.primary_turns), (self.secondary_um, self.secondary_turns)]:
            if size - 2 * turns * (self.width_um + self.gap_um) <= 2 * self.width_um:
                raise ValueError("绕组内孔不足，请增大外径或减小匝数、线宽、间距")

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("layout must be an object")
        try:
            return cls(**value)
        except TypeError as exc:
            raise ValueError(str(exc)) from exc

    def windings(self):
        pitch = self.width_um + self.gap_um
        for prefix, size, turns, dx, layer in [
                ("P", self.primary_um, self.primary_turns, 0, self.primary_layer),
                ("S", self.secondary_um, self.secondary_turns, self.offset_um, self.secondary_layer)]:
            r = (size-self.width_um)/2
            points = [(dx-r, -r)]
            for i in range(turns):
                edge = r-i*pitch
                points.extend([(dx+edge, -edge), (dx+edge, edge),
                               (dx-edge, edge), (dx-edge, -edge+pitch)])
            # Put labels inside the conductor at both open ends.
            pins = [(prefix+"1", (points[0][0]+self.width_um/4, points[0][1])),
                    (prefix+"2", (points[-1][0], points[-1][1]+self.width_um/4))]
            yield layer, points, pins

    def write_gds(self, path):
        import gdstk
        library = gdstk.Library(unit=1e-6, precision=1e-9)
        cell = library.new_cell(self.cell)
        for layer, points, pins in self.windings():
            trace = gdstk.FlexPath(points, self.width_um, joins="miter", layer=layer, datatype=self.datatype)
            cell.add(*trace.to_polygons())
            for name, xy in pins:
                cell.add(gdstk.Label(name, xy, layer=layer, texttype=self.texttype))
        library.write_gds(str(Path(path)))


def new_spec():
    return dict(version=1, layout=asdict(SpiralPair()), ports=[1, 2, 3, 4],
                inputs=["stack.proc"], result="transformer.s4p",
                command=["emx", "{layout}", "transformer", "{input0}",
                         "-p", "P000=P1", "-p", "P001=P2", "-p", "P002=S1", "-p", "P003=S2",
                         "-i", "P000", "-i", "P001", "-i", "P002", "-i", "P003",
                         "--sweep", "1e9", "40e9", "--sweep-stepsize=1e9",
                         "--format=touchstone", "-s", "{result}"])
