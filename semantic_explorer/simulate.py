"""Execute a Base P instruction on rs1, rs2, and rd (prototype simulator)."""

from __future__ import annotations

from typing import Any

from .query import load_kb


class SimulateError(ValueError):
    pass


UNSUPPORTED = {
    "permute_pack",
    "count",
    "dot_product",
    "add_sub",
    "misc",
}


def parse_reg(text: str, bits: int) -> int:
    raw = (text or "").strip().replace("_", "").replace(" ", "")
    if raw == "":
        return 0
    negative = raw.startswith("-")
    body = raw[1:] if negative else raw
    if body.lower().startswith("0x"):
        value = int(body, 16)
    elif body.lower().startswith("0b"):
        value = int(body, 2)
    else:
        value = int(body, 10)
    if negative:
        value = -value
    return value & ((1 << bits) - 1)


def fmt_hex(value: int, bits: int) -> str:
    nibbles = max(2, (bits + 3) // 4)
    return f"0x{value & ((1 << bits) - 1):0{nibbles}X}"


def compact_hex(value: int, bits: int) -> str:
    nibbles = max(2, (bits + 3) // 4)
    return f"{value & ((1 << bits) - 1):0{nibbles}X}"


def to_signed(value: int, bits: int) -> int:
    value &= (1 << bits) - 1
    if value & (1 << (bits - 1)):
        return value - (1 << bits)
    return value


def split_lanes(value: int, width: int, xlen: int) -> list[int]:
    mask = (1 << width) - 1
    return [(value >> (i * width)) & mask for i in range(xlen // width)]


def pack_lanes(lanes: list[int], width: int, xlen: int) -> int:
    out = 0
    mask = (1 << width) - 1
    for i, lane in enumerate(lanes):
        out |= (lane & mask) << (i * width)
    return out & ((1 << xlen) - 1)


def sat_signed(value: int, bits: int) -> tuple[int, bool]:
    lo = -(1 << (bits - 1))
    hi = (1 << (bits - 1)) - 1
    if value < lo:
        return lo & ((1 << bits) - 1), True
    if value > hi:
        return hi, True
    return value & ((1 << bits) - 1), False


def sat_unsigned(value: int, bits: int) -> tuple[int, bool]:
    hi = (1 << bits) - 1
    if value < 0:
        return 0, True
    if value > hi:
        return hi, True
    return value, False


def clamp_result(value: int, bits: int, signedness: str, saturating: bool) -> tuple[int, bool]:
    if not saturating:
        return value & ((1 << bits) - 1), False
    if signedness == "unsigned":
        return sat_unsigned(value, bits)
    return sat_signed(value, bits)


def find_instruction(inst_id: str) -> dict[str, Any]:
    for inst in load_kb()["instructions"]:
        if inst["id"] == inst_id or inst["mnemonic"].lower() == inst_id.lower():
            return inst
    raise SimulateError(f"Unknown instruction {inst_id}")


def resolve_xlen(inst: dict[str, Any], requested: int | None) -> int:
    if requested in (32, 64):
        if inst["xlen"] == "RV32" and requested == 64 and not (
            inst["register_pair"] or inst["double_wide"] or inst["widening"]
        ):
            raise SimulateError("This instruction is RV32-only.")
        if inst["xlen"] == "RV64" and requested == 32:
            raise SimulateError("This instruction is RV64-only.")
        if inst["xlen"] == "RV32" and (inst["register_pair"] or inst["double_wide"] or inst["widening"]):
            return 64
        return requested
    if inst["xlen"] == "RV64":
        return 64
    if inst["register_pair"] or inst["double_wide"] or inst["widening"]:
        return 64
    return 32


def src2_lanes(s1: list[int], s2: list[int], inst: dict[str, Any]) -> list[int]:
    lanes = list(s2)
    if inst["scalar_second_operand"] or inst["has_immediate"]:
        lanes = [s2[0]] * len(s1)
    if inst["crossed_operands"] and len(lanes) >= 2:
        crossed = lanes[:]
        for i in range(0, len(crossed) - 1, 2):
            crossed[i], crossed[i + 1] = crossed[i + 1], crossed[i]
        lanes = crossed
    return lanes


def lane_note(raw: int, bits: int, signedness: str) -> dict[str, Any]:
    return {
        "hex": fmt_hex(raw, bits),
        "compact": compact_hex(raw, bits),
        "bits": bits,
        "unsigned": raw,
        "signed": to_signed(raw, bits),
        "signedness": signedness,
    }


def perform(
    inst_id: str,
    rs1_text: str,
    rs2_text: str,
    rd_text: str,
    xlen: int | None = None,
) -> dict[str, Any]:
    inst = find_instruction(inst_id)
    bits = resolve_xlen(inst, xlen)
    width = inst["element_width_bits"] or bits
    if bits % width != 0:
        raise SimulateError(f"Element width {width} does not fit XLEN {bits}.")

    rs1 = parse_reg(rs1_text, bits)
    rs2 = parse_reg(rs2_text, bits)
    rd_in = parse_reg(rd_text, bits)
    op = inst["operation_type"]
    if op in UNSUPPORTED:
        raise SimulateError(
            f"{inst['mnemonic']} ({op.replace('_', ' ')}) is not simulated yet. "
            "Try an add, sub, abs, min/max, compare, shift, clip, or multiply."
        )
    if inst["lane_select"]:
        raise SimulateError("Lane-select forms (H00/B0/…) are not simulated yet.")
    if inst["q_format"]:
        raise SimulateError("Q-format multiply is not simulated yet.")

    s1 = split_lanes(rs1, width, bits)
    s2 = split_lanes(rs2, width, bits)
    din = split_lanes(rd_in, width, bits)
    b2 = src2_lanes(s1, s2, inst)
    vxsat = False
    signedness = inst["signedness"]
    saturating = inst["saturating"]
    rounding = inst["rounding"]
    averaging = inst["averaging"]

    def as_int(lane: int, which: str = signedness) -> int:
        if which == "unsigned":
            return lane
        return to_signed(lane, width)

    out_lanes: list[int] = []
    lane_trace: list[dict[str, Any]] = []

    if op in {"add", "sub", "shift_add"}:
        for i, (a, b) in enumerate(zip(s1, b2)):
            ia, ib = as_int(a), as_int(b)
            if op == "shift_add" or "SH1ADD" in inst["mnemonic"]:
                shifted, sat1 = clamp_result(ia << 1, width, signedness, saturating)
                ia = as_int(shifted)
                vxsat = vxsat or sat1
                raw = ia + ib
            elif op == "sub":
                raw = ia - ib
            else:
                raw = ia + ib
            if averaging:
                raw = (raw + (1 if rounding else 0)) >> 1
            result, sat = clamp_result(raw, width, signedness, saturating)
            vxsat = vxsat or sat
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": lane_note(b, width, signedness),
                    "rd": lane_note(result, width, signedness),
                    "saturated": sat,
                }
            )

    elif op == "abs_diff":
        for i, (a, b) in enumerate(zip(s1, b2)):
            ia, ib = as_int(a), as_int(b)
            raw = abs(ia - ib)
            result, sat = clamp_result(raw, width, "unsigned" if signedness == "unsigned" else "signed", saturating)
            vxsat = vxsat or sat
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": lane_note(b, width, signedness),
                    "rd": lane_note(result, width, signedness),
                    "saturated": sat,
                }
            )

    elif op == "minmax":
        take_max = "MAX" in inst["mnemonic"]
        for i, (a, b) in enumerate(zip(s1, b2)):
            ia, ib = as_int(a), as_int(b)
            chosen = max(ia, ib) if take_max else min(ia, ib)
            result = chosen & ((1 << width) - 1)
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": lane_note(b, width, signedness),
                    "rd": lane_note(result, width, signedness),
                    "saturated": False,
                }
            )

    elif op == "compare":
        for i, (a, b) in enumerate(zip(s1, b2)):
            ia, ib = as_int(a), as_int(b)
            name = inst["mnemonic"]
            if "EQ" in name:
                ok = ia == ib
            elif "LTU" in name or (signedness == "unsigned" and "LT" in name):
                ok = a < b
            else:
                ok = ia < ib
            result = ((1 << width) - 1) if ok else 0
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": lane_note(b, width, signedness),
                    "rd": lane_note(result, width, "unsigned"),
                    "saturated": False,
                }
            )

    elif op == "shift":
        shamt_bits = rs2 & 0xFF
        sshamt = to_signed(shamt_bits, 8)
        left_name = any(tag in inst["mnemonic"] for tag in ("SLL", "SLA", "SHL"))
        arith = any(tag in inst["mnemonic"] for tag in ("SRA", "SHA"))
        sat_shift = saturating or "SSHL" in inst["mnemonic"] or "SSHA" in inst["mnemonic"]
        for i, a in enumerate(s1):
            ia = as_int(a)
            if "SSHL" in inst["mnemonic"] or "SSHA" in inst["mnemonic"] or inst["mnemonic"] in {"SHL", "SHA", "SHLR", "SHAR"}:
                amt = sshamt
            else:
                amt = shamt_bits if inst["has_immediate"] else (rs2 & 0x1F)
            if amt < 0:
                dist = min(-amt, width if arith else width)
                if arith:
                    raw = ia >> dist
                else:
                    raw = a >> dist
                result, sat = raw & ((1 << width) - 1), False
            else:
                raw = ia << amt if signedness != "unsigned" else a << amt
                if sat_shift and amt > 0:
                    result, sat = clamp_result(raw, width, "signed" if arith or signedness != "unsigned" else "unsigned", True)
                else:
                    result, sat = (raw & ((1 << width) - 1)), False
            vxsat = vxsat or sat
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": {**lane_note(shamt_bits, 8, "shift"), "signed": sshamt},
                    "rd": lane_note(result, width, signedness),
                    "saturated": sat,
                }
            )

    elif op == "saturate_clip":
        src_width = width * 2 if inst["narrowing"] else width
        if inst["narrowing"] and bits % src_width != 0:
            src_width = width
        src = split_lanes(rs1, src_width, bits) if src_width <= bits else split_lanes(rs1, width, bits)
        n = bits // width
        shamt = rs2 & 0x1F if inst["has_immediate"] or "CLIP" in inst["mnemonic"] else 0
        for i in range(n):
            src_lane = src[i] if i < len(src) else 0
            if src_width != width and i < len(src):
                val = to_signed(src[i], src_width) if signedness != "unsigned" else src[i]
            else:
                val = as_int(src_lane) if signedness != "unsigned" else src_lane
            if shamt:
                if rounding:
                    val = (val + (1 << (shamt - 1))) >> shamt
                else:
                    val = val >> shamt
            result, sat = clamp_result(val, width, signedness, True)
            vxsat = vxsat or sat
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(src_lane if i < len(src) else 0, min(src_width, bits) if src_width <= bits else width, signedness),
                    "rs2": lane_note(shamt, 8, "shift"),
                    "rd": lane_note(result, width, signedness),
                    "saturated": sat,
                }
            )

    elif op in {"multiply", "multiply_accumulate"}:
        mixed = signedness == "mixed"
        for i, (a, b) in enumerate(zip(s1, b2)):
            ia = to_signed(a, width)
            ib = b if (mixed or signedness == "unsigned") else to_signed(b, width)
            if signedness == "unsigned":
                ia = a
            raw = ia * ib
            dest = din[i] if inst["accumulating"] or op == "multiply_accumulate" else 0
            dest_i = to_signed(dest, width) if signedness != "unsigned" else dest
            if inst["accumulating"] or op == "multiply_accumulate":
                raw = dest_i + raw
            if rounding:
                raw += 1 << (width - 1)
                raw >>= width
            result, sat = clamp_result(raw, width, signedness if signedness != "mixed" else "signed", saturating)
            vxsat = vxsat or sat
            out_lanes.append(result)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(a, width, signedness),
                    "rs2": lane_note(b, width, signedness),
                    "rd": lane_note(result, width, signedness),
                    "saturated": sat,
                }
            )

    elif op == "horizontal_reduction":
        total = as_int(split_lanes(rs2, bits, bits)[0], signedness) if signedness != "unsigned" else rs2
        if signedness == "unsigned":
            total = rs2
            for lane in s1:
                total += lane
        else:
            total = to_signed(rs2, bits)
            for lane in s1:
                total += to_signed(lane, width)
        result, sat = clamp_result(total, bits, signedness, saturating)
        vxsat = vxsat or sat
        rd_out = result
        return _payload(inst, bits, width, rs1, rs2, rd_in, rd_out, vxsat, [
            {
                "lane": 0,
                "rs1": {**lane_note(rs1, bits, "signed"), "signedness": "vector"},
                "rs2": lane_note(rs2 & ((1 << bits) - 1), bits, signedness),
                "rd": lane_note(rd_out, bits, signedness),
                "saturated": sat,
            }
        ])

    elif op == "sign_extend":
        src_w = 8 if inst["mnemonic"].endswith(".B") else 16
        n = bits // width
        for i in range(n):
            chunk = (rs1 >> (i * width)) & ((1 << src_w) - 1)
            ext = to_signed(chunk, src_w) & ((1 << width) - 1)
            out_lanes.append(ext)
            lane_trace.append(
                {
                    "lane": i,
                    "rs1": lane_note(chunk, src_w, "signed"),
                    "rs2": lane_note(0, width, signedness),
                    "rd": lane_note(ext, width, "signed"),
                    "saturated": False,
                }
            )

    elif op == "load_immediate":
        imm = parse_reg(rs2_text, bits)
        rd_out = imm & ((1 << bits) - 1)
        return _payload(inst, bits, width, rs1, rs2, rd_in, rd_out, False, [])

    else:
        raise SimulateError(f"No simulator for operation type {op}.")

    rd_out = pack_lanes(out_lanes, width, bits)
    return _payload(inst, bits, width, rs1, rs2, rd_in, rd_out, vxsat, lane_trace)


COMPARE_FIELDS = (
    ("operation_type", "Operation"),
    ("xlen", "XLEN"),
    ("element_width_bits", "Element width"),
    ("signedness", "Signedness"),
    ("saturating", "Saturating"),
    ("uses_vxsat", "Writes vxsat"),
    ("rounding", "Rounding"),
    ("averaging", "Averaging"),
    ("widening", "Widening"),
    ("narrowing", "Narrowing"),
    ("accumulating", "Accumulating"),
    ("scalar_second_operand", "Scalar rs2"),
    ("register_pair", "Register pair"),
    ("privilege", "Privilege"),
    ("exception_behavior", "Exceptions"),
)


def splat(lane: int, width: int, xlen: int) -> int:
    count = max(1, xlen // width)
    return pack_lanes([lane & ((1 << width) - 1)] * count, width, xlen)


def overflow_example(inst_id: str, xlen: int | None = None) -> dict[str, Any]:
    inst = find_instruction(inst_id)
    bits = resolve_xlen(inst, xlen)
    width = inst["element_width_bits"] or bits
    max_s = (1 << (width - 1)) - 1
    min_s = 1 << (width - 1)
    max_u = (1 << width) - 1
    one = splat(1, width, bits)
    candidates: list[tuple[int, int, int]] = []
    op = inst["operation_type"]
    if "SH1ADD" in inst["mnemonic"]:
        candidates.append((splat(1 << (width - 2), width, bits), one, 0))
        candidates.append((splat(max_s, width, bits), splat(max_s, width, bits), 0))
    if op in {"add", "shift_add"}:
        candidates += [
            (splat(max_s, width, bits), one, 0),
            (splat(max_u, width, bits), one, 0),
            (splat(max_s, width, bits), splat(max_s, width, bits), 0),
        ]
    if op == "sub":
        candidates += [(splat(min_s, width, bits), one, 0), (0, one, 0)]
    if op == "shift":
        candidates += [
            (splat(max_s, width, bits), 1, 0),
            (splat(1 << max(width - 2, 1), width, bits), 2, 0),
            (splat(max_s, width, bits), 7, 0),
        ]
    if op == "saturate_clip":
        src_w = width * 2 if inst["narrowing"] and bits % (width * 2) == 0 else width
        too_big = 1 << width
        candidates += [
            (splat(too_big, src_w, bits), 0, 0),
            (splat(max_u, src_w, bits), 0, 0),
            (splat(max_s + 1 if max_s + 1 <= ((1 << src_w) - 1) else max_u, src_w, bits), 1, 0),
        ]
    if op in {"multiply", "multiply_accumulate"}:
        candidates += [
            (splat(max_s, width, bits), splat(max_s, width, bits), 0),
            (splat(max_s, width, bits), splat(2, width, bits), 0),
        ]
    if op == "abs_diff":
        candidates += [(splat(min_s, width, bits), splat(max_s, width, bits), 0)]
    if op == "horizontal_reduction":
        candidates += [(splat(max_s, width, bits), splat(max_s, bits, bits), 0)]
    candidates += [
        (splat(max_s, width, bits), one, 0),
        (splat(max_s, width, bits), splat(max_s, width, bits), 0),
        (splat(min_s, width, bits), one, 0),
    ]

    last_error = None
    last_ok = None
    seen: set[tuple[int, int, int]] = set()
    for rs1, rs2, rd in candidates:
        key = (rs1, rs2, rd)
        if key in seen:
            continue
        seen.add(key)
        try:
            result = perform(
                inst_id,
                fmt_hex(rs1, bits),
                fmt_hex(rs2, bits),
                fmt_hex(rd, bits),
                xlen,
            )
        except SimulateError as exc:
            last_error = exc
            continue
        last_ok = result
        if result["vxsat"]:
            return {
                "found": True,
                "saturates": True,
                "hint": "Loaded inputs that overflow a lane. Perform should set vxsat to 1.",
                "rs1": result["registers"]["rs1"]["hex"],
                "rs2": result["registers"]["rs2"]["hex"],
                "rd": result["registers"]["rd_before"]["hex"],
                "xlen": bits,
                "result": result,
            }
    if last_ok:
        return {
            "found": True,
            "saturates": False,
            "hint": (
                "This instruction does not set vxsat (it wraps or has no saturation). "
                "Loaded a near-overflow example so you can still see the lanes."
            ),
            "rs1": last_ok["registers"]["rs1"]["hex"],
            "rs2": last_ok["registers"]["rs2"]["hex"],
            "rd": last_ok["registers"]["rd_before"]["hex"],
            "xlen": bits,
            "result": last_ok,
        }
    raise SimulateError(str(last_error) if last_error else "Could not build an overflow example.")


def compare_instructions(
    id_a: str,
    id_b: str,
    rs1_text: str,
    rs2_text: str,
    rd_text: str,
    xlen: int | None = None,
) -> dict[str, Any]:
    inst_a = find_instruction(id_a)
    inst_b = find_instruction(id_b)
    properties = []
    for key, label in COMPARE_FIELDS:
        va, vb = inst_a.get(key), inst_b.get(key)
        if key == "operation_type":
            va, vb = pretty_op(va), pretty_op(vb)
        elif key == "element_width_bits":
            va = f"{va}-bit" if va else "XLEN"
            vb = f"{vb}-bit" if vb else "XLEN"
        properties.append({"field": label, "a": _fmt_prop(va), "b": _fmt_prop(vb), "same": va == vb})

    runs: dict[str, Any] = {}
    for inst in (inst_a, inst_b):
        try:
            runs[inst["id"]] = perform(inst["id"], rs1_text, rs2_text, rd_text, xlen)
        except SimulateError as exc:
            runs[inst["id"]] = {"error": str(exc), "mnemonic": inst["mnemonic"], "id": inst["id"]}
    return {
        "a": {"id": inst_a["id"], "mnemonic": inst_a["mnemonic"]},
        "b": {"id": inst_b["id"], "mnemonic": inst_b["mnemonic"]},
        "properties": properties,
        "runs": runs,
    }


def pretty_op(op: Any) -> str:
    return str(op).replace("_", " ")


def _fmt_prop(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if value is None:
        return "—"
    return str(value)


def _payload(
    inst: dict[str, Any],
    bits: int,
    width: int,
    rs1: int,
    rs2: int,
    rd_in: int,
    rd_out: int,
    vxsat: bool,
    lanes: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "mnemonic": inst["mnemonic"],
        "id": inst["id"],
        "xlen": bits,
        "element_width_bits": width,
        "registers": {
            "rs1": {"hex": fmt_hex(rs1, bits), "unsigned": rs1, "signed": to_signed(rs1, bits)},
            "rs2": {"hex": fmt_hex(rs2, bits), "unsigned": rs2, "signed": to_signed(rs2, bits)},
            "rd_before": {"hex": fmt_hex(rd_in, bits), "unsigned": rd_in, "signed": to_signed(rd_in, bits)},
            "rd": {"hex": fmt_hex(rd_out, bits), "unsigned": rd_out, "signed": to_signed(rd_out, bits)},
        },
        "vxsat": int(vxsat),
        "lanes": lanes,
        "note": (
            "rd is written with the result. rs1 and rs2 do not change. "
            "vxsat is 1 if any lane saturated."
            if inst["uses_vxsat"] or vxsat
            else "rd is written with the result. rs1 and rs2 do not change."
        ),
    }
