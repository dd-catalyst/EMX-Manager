"""Transactional parameter edits shared by the desktop controls and assistant."""
from copy import deepcopy
from dataclasses import asdict
import http.client
import json
import math
import re

from .layout import SpiralPair


LABELS = dict(primary_um="初级外径", secondary_um="次级外径", width_um="线宽", gap_um="间距",
              primary_turns="初级匝数", secondary_turns="次级匝数", offset_um="次级偏移",
              primary_layer="初级层号", secondary_layer="次级层号", datatype="导体类型",
              texttype="标签类型", start_ghz="起始频率", stop_ghz="终止频率", step_ghz="扫频步长",
              ports="端口顺序")
SWEEP = ("start_ghz", "stop_ghz", "step_ghz")


def parameters(spec):
    values = {}
    if "layout" in spec:
        values.update(asdict(SpiralPair.from_dict(spec["layout"])))
        del values["cell"]
    args = spec.get("command", [])
    if isinstance(args, list) and "--sweep" in args and args.count("--sweep") == 1:
        i = args.index("--sweep")
        steps = [a for a in args if isinstance(a, str) and a.startswith("--sweep-stepsize=")]
        if len(steps) == 1 and i+2 < len(args):
            try:
                sweep = [float(a)/1e9 for a in (args[i+1], args[i+2], steps[0].split("=")[1])]
                values.update(zip(SWEEP, sweep))
            except (ValueError, TypeError):
                pass
    values["ports"] = " ".join(map(str, spec["ports"]))
    return values


def apply_changes(spec, changes):
    current = parameters(spec)
    result = deepcopy(spec)
    layout = dict(result.get("layout", {}))
    for key, value in changes.items():
        if key not in current:
            raise ValueError(f"当前 spec 没有可编辑的 {LABELS.get(key, key)}")
        if key == "ports":
            ports = [int(n) for n in re.split(r"[\s,，]+", str(value).strip())]
            if sorted(ports) != [1, 2, 3, 4]:
                raise ValueError("端口顺序需要包含 1 至 4 各一次")
            result["ports"] = ports
            continue
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("参数需要有限数值")
        if key in SWEEP:
            current[key] = number
        elif key.endswith("_um"):
            layout[key] = number
        elif number.is_integer():
            layout[key] = int(number)
        else:
            raise ValueError(f"{LABELS[key]}须为整数")
    if layout and any(k in layout for k in changes):
        result["layout"] = asdict(SpiralPair.from_dict(layout))
    if any(k in changes for k in SWEEP):
        start, stop, step = [current[k]*1e9 for k in SWEEP]
        if not all(math.isfinite(v) for v in (start, stop, step)) or not (0 < start <= stop and step > 0):
            raise ValueError("变压器分析要求 0 < 起始频率 ≤ 终止频率，步长大于零")
        args = result["command"]
        i = args.index("--sweep")
        args[i+1:i+3] = [str(start), str(stop)]
        j = next(j for j, a in enumerate(args) if a.startswith("--sweep-stepsize="))
        args[j] = "--sweep-stepsize=" + str(step)
    return result


def builtin_reply(spec, message):
    values = parameters(spec)
    message = message.strip().rstrip("。.!！")
    if re.fullmatch(r"(?:查看|显示|列出|当前|现在的|查询)?(?:当前|现在的)?参数(?:是什么|有哪些)?[？?]?|show parameters", message, re.I):
        return "，".join(f"{LABELS[k]} {v}" for k, v in values.items()), {}
    changes = {}
    for clause in re.split(r"[,，;；]\s*(?:然后|并且)?|然后|并且", message):
        clause = clause.strip()
        if clause in ("反接次级", "对调次级端口", "交换次级端口"):
            p = values["ports"].split()
            changes["ports"] = " ".join(p[:2] + p[2:][::-1])
            continue
        number = r"(-?(?:\d+(?:\.\d*)?|\.\d+))"
        sweep = re.fullmatch(r"(?:把|将)?扫频(?:范围)?(?:改为|设为|从|设置为)?\s*" + number +
                             r"\s*(?:GHz)?\s*(?:到|至|~|–|-)\s*" + number + r"\s*GHz", clause, re.I)
        if sweep:
            changes.update(zip(SWEEP[:2], sweep.groups()))
            continue
        matched = False
        for key, label in LABELS.items():
            unit = (r"(?:µm|μm|um|微米)?" if key.endswith("_um") else
                    r"(?:GHz)?" if key in SWEEP else r"(?:匝)?" if key.endswith("_turns") else "")
            if key == "ports":
                continue
            match = re.fullmatch(r"(?:请)?(?:把|将)?\s*(?:" + label + "|" + key +
                                 r")\s*(改为|调到|改成|设为|设置为|增加到|增加|减少|加宽|减小|=)?\s*" +
                                 number + r"\s*" + unit, clause, re.I)
            if match:
                op, amount = match.groups()
                value = float(amount)
                if op in ("增加", "减少", "加宽", "减小"):
                    if key not in values:
                        raise ValueError(f"当前 spec 没有{label}")
                    value = float(changes.get(key, values[key])) + (-value if op in ("减少", "减小") else value)
                changes[key] = value
                matched = True
                break
        if not matched:
            raise ValueError("离线指令示例：线宽改为 6 µm，间距增加 1 µm；或输入「显示参数」。自由问答可选本机 Ollama。")
    apply_changes(spec, changes)
    return "建议修改", changes


def model_reply(spec, message, model, history):
    fields = parameters(spec)
    schema = {"type": "object", "properties": {
        "reply": {"type": "string"},
        "changes": {"type": "array", "items": {"type": "object", "properties": {
            "field": {"type": "string", "enum": list(fields)}, "value": {"type": "string"}},
            "required": ["field", "value"]}}}, "required": ["reply", "changes"]}
    context = ("你是 EMX 参数编辑助手。以中文回答。只在用户要求修改时建议具体的新值，"
               "不确定时提问。长度 µm，频率 GHz。ports 是四个空格分隔的序号。"
               "你无法执行命令或仿真。当前参数：" + json.dumps(fields, ensure_ascii=False))
    payload = dict(model=model, stream=False, format=schema, options={"temperature": 0},
                   messages=[dict(role="system", content=context)] + history[-8:] +
                            [dict(role="user", content=message)])
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=60)
    try:
        conn.request("POST", "/api/chat", json.dumps(payload).encode(), {"Content-Type": "application/json"})
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError(f"Ollama HTTP {res.status}，请检查本机模型名称和服务状态")
        data = json.loads(json.loads(res.read(512*1024))["message"]["content"])
        if not isinstance(data["reply"], str) or not isinstance(data["changes"], list):
            raise ValueError("模型回复格式不正确")
        changes = {item["field"]: item["value"] for item in data["changes"]}
        apply_changes(spec, changes)
        return data["reply"], changes
    finally:
        conn.close()
