"""Parse LLVM RISCVInstrInfoP.td into 32-bit field layouts for the explorer."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TD_PATH = ROOT / "data" / "RISCVInstrInfoP.td"

OP = "0110011"
OP_IMM = "0010011"
OP_32 = "0111011"
OP_IMM_32 = "0011011"


def field(hi: int, lo: int, name: str, bits: str) -> dict[str, Any]:
    return {
        "hi": hi,
        "lo": lo,
        "name": name,
        "bits": bits,
        "width": hi - lo + 1,
    }


def bval(token: str) -> str | None:
    token = token.strip()
    if token.startswith("0b"):
        return token[2:]
    if token.startswith("{") and token.endswith("}"):
        parts = [bval(p) for p in token[1:-1].split(",")]
        if all(parts):
            return "".join(parts)  # type: ignore[arg-type]
    return None


def split_args(blob: str) -> list[str]:
    args: list[str] = []
    cur: list[str] = []
    depth = 0
    in_str = False
    for ch in blob:
        if in_str:
            cur.append(ch)
            if ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            cur.append(ch)
            continue
        if ch in "<(":
            depth += 1
            cur.append(ch)
        elif ch in ">)":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            piece = "".join(cur).strip()
            if piece:
                args.append(piece)
            cur = []
        else:
            cur.append(ch)
    piece = "".join(cur).strip()
    if piece:
        args.append(piece)
    return args


def positionals(args: list[str]) -> list[str]:
    out = []
    for arg in args:
        if "=" in arg.split('"')[0]:
            continue
        out.append(arg)
    return out


def bits_only(args: list[str]) -> list[str]:
    found = []
    for arg in positionals(args):
        bits = bval(arg)
        if bits is not None:
            found.append(bits)
    return found


def pack_fields(fields: list[dict[str, Any]], format_name: str, opcode_name: str) -> dict[str, Any]:
    fields = sorted(fields, key=lambda f: -f["hi"])
    word = 0
    placeholders = {
        "rd": 0b00001,
        "rs1": 0b00010,
        "rs2": 0b00011,
        "rdp": 0b0001,
        "rs1p": 0b0001,
        "rs2p": 0b0001,
        "shamt": 0b00001,
        "imm": 0,
        "imm8": 0,
        "imm10": 0,
        "imm0": 0,
        "imm9": 0,
        "imm9:1": 0,
        "imm8:0": 0,
        "w-uimm": 0,
    }
    for f in fields:
        raw = f["bits"]
        if raw in placeholders:
            val = placeholders[raw]
        elif all(ch in "01" for ch in raw):
            val = int(raw, 2)
        else:
            val = 0
        f["bits"] = format(val & ((1 << f["width"]) - 1), f"0{f['width']}b")
        word |= (val & ((1 << f["width"]) - 1)) << f["lo"]
    return {
        "format": format_name,
        "opcode_name": opcode_name,
        "example_hex": f"0x{word:08X}",
        "example_bin": f"{word:032b}",
        "fields": fields,
        "note": "Example word uses rd=x1, rs1=x2, rs2=x3 (or even-pair x2). Immediate/shamt = 0 or 1.",
        "source": "LLVM RISCVInstrInfoP.td (Base P, experimental)",
    }


def layout_binary_rr(args: list[str]) -> dict[str, Any]:
    f, w, funct3 = bits_only(args)[:3]
    return pack_fields(
        [
            field(31, 31, "1", "1"),
            field(30, 27, "f", f),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", funct3),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_32),
        ],
        "R-type OP-32",
        "OP-32",
    )


def layout_binary_scalar_rr(args: list[str]) -> dict[str, Any]:
    f, w, funct3 = bits_only(args)[:3]
    return pack_fields(
        [
            field(31, 31, "1", "1"),
            field(30, 28, "f", f),
            field(27, 27, "1", "1"),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", funct3),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "scalar OP-IMM-32",
        "OP-IMM-32",
    )


def layout_ternary_rrr(args: list[str]) -> dict[str, Any]:
    f, w, funct3 = bits_only(args)[:3]
    return pack_fields(
        [
            field(31, 31, "1", "1"),
            field(30, 27, "f", f),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", funct3),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_32),
        ],
        "R-type accumulate OP-32",
        "OP-32",
    )


def layout_unary_ri(args: list[str]) -> dict[str, Any]:
    w, uf = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 27, "11100", "11100"),
            field(26, 25, "w", w),
            field(24, 20, "uf", uf),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", "010"),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "unary OP-IMM-32",
        "OP-IMM-32",
    )


def layout_shift(kind: str, args: list[str]) -> dict[str, Any]:
    bits = bits_only(args)
    f, funct3 = bits[0], bits[1]
    if kind == "B":
        mid = [field(26, 23, "0001", "0001"), field(22, 20, "shamt", "shamt")]
    elif kind == "H":
        mid = [field(26, 24, "001", "001"), field(23, 20, "shamt", "shamt")]
    elif kind == "W":
        mid = [field(26, 25, "01", "01"), field(24, 20, "shamt", "shamt")]
    else:
        mid = [field(26, 26, "1", "1"), field(25, 20, "shamt", "shamt")]
    return pack_fields(
        [
            field(31, 31, "1", "1"),
            field(30, 28, "f", f),
            field(27, 27, "0", "0"),
            *mid,
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", funct3),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        f"shift-{kind} OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pair_binary(args: list[str], bit20: str, bit15: str) -> dict[str, Any]:
    f, w = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "1", "1"),
            field(30, 27, "f", f),
            field(26, 25, "w", w),
            field(24, 21, "rs2p", "rs2p"),
            field(20, 20, "bit20", bit20),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 15, "bit15", bit15),
            field(14, 12, "funct3", "110"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "register-pair OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pli(args: list[str], kind: str) -> dict[str, Any]:
    funct7 = bits_only(args)[0]
    if kind == "B":
        imm_fields = [
            field(24, 24, "0", "0"),
            field(23, 16, "imm8", "imm8"),
            field(15, 15, "0", "0"),
        ]
    elif kind == "UI":
        imm_fields = [
            field(24, 24, "imm0", "imm"),
            field(23, 15, "imm9:1", "imm"),
        ]
    else:
        imm_fields = [
            field(24, 16, "imm8:0", "imm"),
            field(15, 15, "imm9", "imm"),
        ]
    return pack_fields(
        [
            field(31, 25, "funct7", funct7),
            *imm_fields,
            field(14, 12, "funct3", "010"),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "load-immediate OP-IMM-32",
        "OP-IMM-32",
    )


def layout_unary_r(args: list[str], opcode: str, opcode_name: str) -> dict[str, Any]:
    funct12, funct3 = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 20, "funct12", funct12),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", funct3),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", opcode),
        ],
        f"I-type {opcode_name}",
        opcode_name,
    )


def _shamt_mid(kind: str) -> list[dict[str, Any]]:
    if kind == "B":
        return [field(26, 23, "0001", "0001"), field(22, 20, "shamt", "shamt")]
    if kind == "H":
        return [field(26, 24, "001", "001"), field(23, 20, "shamt", "shamt")]
    if kind == "W":
        return [field(26, 25, "01", "01"), field(24, 20, "shamt", "shamt")]
    return [field(26, 26, "1", "1"), field(25, 20, "shamt", "shamt")]


def layout_widening_shift_ri(kind: str, args: list[str]) -> dict[str, Any]:
    f = bits_only(args)[0]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "0", "0"),
            *_shamt_mid(kind),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", "010"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        f"widening-shift-{kind} OP-IMM-32",
        "OP-IMM-32",
    )


def layout_narrowing_shift_ri(kind: str, args: list[str]) -> dict[str, Any]:
    f = bits_only(args)[0]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "0", "0"),
            *_shamt_mid(kind),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 12, "funct4", "1100"),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        f"narrowing-shift-{kind} OP-IMM-32",
        "OP-IMM-32",
    )


def layout_narrowing_shift_rr(args: list[str]) -> dict[str, Any]:
    f, w = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "1", "1"),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 12, "funct4", "1100"),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "narrowing-shift OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pair_shift_ri(kind: str, args: list[str]) -> dict[str, Any]:
    bits = bits_only(args)
    f, direction = bits[0], bits[1]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "0", "0"),
            *_shamt_mid(kind),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 15, "dir", direction),
            field(14, 12, "funct3", "110"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        f"pair-shift-{kind} OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pair_shift_rr(args: list[str]) -> dict[str, Any]:
    f, w, direction = bits_only(args)[:3]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "1", "1"),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 15, "dir", direction),
            field(14, 12, "funct3", "110"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "pair-shift OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pair_unary(args: list[str]) -> dict[str, Any]:
    w, uf = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 27, "f", "1100"),
            field(26, 25, "w", w),
            field(24, 20, "uf", uf),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 15, "0", "0"),
            field(14, 12, "funct3", "110"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "pair-unary OP-IMM-32",
        "OP-IMM-32",
    )


def layout_widening_shift_rr(args: list[str]) -> dict[str, Any]:
    f, w = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "1", "1"),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", "010"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "widening-shift OP-IMM-32",
        "OP-IMM-32",
    )


def layout_pair_load_imm(args: list[str]) -> dict[str, Any]:
    quoted = [a.strip('"') for a in args if a.startswith('"') and a.endswith('"')]
    mnem = quoted[0].lower() if quoted else ""
    if "plui" in mnem:
        kind = "UI"
    elif mnem.endswith(".b") or ".db" in mnem:
        kind = "B"
    else:
        kind = "H"
    enc = layout_pli(args, kind)
    fields = [f for f in enc["fields"] if f["name"] != "rd"]
    fields.extend(
        [
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "0", "0"),
        ]
    )
    return pack_fields(fields, "pair-load-immediate OP-IMM-32", "OP-IMM-32")


def layout_widening_binary(args: list[str]) -> dict[str, Any]:
    f, w = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 27, "f", f),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 15, "rs1", "rs1"),
            field(14, 12, "funct3", "010"),
            field(11, 8, "rdp", "rdp"),
            field(7, 7, "1", "1"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "widening OP-IMM-32",
        "OP-IMM-32",
    )


def layout_narrowing_binary(args: list[str]) -> dict[str, Any]:
    f, w = bits_only(args)[:2]
    return pack_fields(
        [
            field(31, 31, "0", "0"),
            field(30, 28, "f", f),
            field(27, 27, "1", "1"),
            field(26, 25, "w", w),
            field(24, 20, "rs2", "rs2"),
            field(19, 16, "rs1p", "rs1p"),
            field(15, 12, "funct4", "0100"),
            field(11, 7, "rd", "rd"),
            field(6, 0, "opcode", OP_IMM_32),
        ],
        "narrowing OP-IMM-32",
        "OP-IMM-32",
    )


LAYOUTS = {
    "RVPBinary_rr": layout_binary_rr,
    "RVPBinaryScalar_rr": layout_binary_scalar_rr,
    "RVPTernary_rrr": layout_ternary_rrr,
    "RVPUnary_ri": layout_unary_ri,
    "RVPShiftB_ri": lambda a: layout_shift("B", a),
    "RVPShiftH_ri": lambda a: layout_shift("H", a),
    "RVPShiftW_ri": lambda a: layout_shift("W", a),
    "RVPShiftD_ri": lambda a: layout_shift("D", a),
    "RVPPairBinary_rr": lambda a: layout_pair_binary(a, "0", "0"),
    "RVPPairBinaryExchanged_rr": lambda a: layout_pair_binary(a, "1", "1"),
    "RVPPairBinaryShift_rr": lambda a: layout_pair_binary(a, "1", "0"),
    "RVPPairBinaryPack_rr": lambda a: layout_pair_binary(a, "0", "1"),
    "RVPWideningBinary_rr": layout_widening_binary,
    "RVPWideningTernary_rrr": layout_widening_binary,
    "RVPNarrowingBinary_rr": layout_narrowing_binary,
    "PLI_i": lambda a: layout_pli(a, "H"),
    "PLUI_i": lambda a: layout_pli(a, "UI"),
    "RVPLoadImm_i": lambda a: layout_pli(a, "B"),
    "RVPPairLoadImm_i": layout_pair_load_imm,
    "Unary_r": lambda a: layout_unary_r(a, OP_IMM, "OP-IMM"),
    "UnaryW_r": lambda a: layout_unary_r(a, OP_IMM_32, "OP-IMM-32"),
    "RVPWideningShiftB_ri": lambda a: layout_widening_shift_ri("B", a),
    "RVPWideningShiftH_ri": lambda a: layout_widening_shift_ri("H", a),
    "RVPWideningShiftW_ri": lambda a: layout_widening_shift_ri("W", a),
    "RVPWideningShift_rr": layout_widening_shift_rr,
    "RVPNarrowingShiftB_ri": lambda a: layout_narrowing_shift_ri("B", a),
    "RVPNarrowingShiftH_ri": lambda a: layout_narrowing_shift_ri("H", a),
    "RVPNarrowingShiftW_ri": lambda a: layout_narrowing_shift_ri("W", a),
    "RVPNarrowingShift_rr": layout_narrowing_shift_rr,
    "RVPPairShiftB_ri": lambda a: layout_pair_shift_ri("B", a),
    "RVPPairShiftH_ri": lambda a: layout_pair_shift_ri("H", a),
    "RVPPairShiftW_ri": lambda a: layout_pair_shift_ri("W", a),
    "RVPPairShift_rr": layout_pair_shift_rr,
    "RVPPairUnary_r": layout_pair_unary,
}


def iter_defs(text: str):
    pattern = re.compile(r"\bdef\s+(\w+)\s*:\s*(\w+)\s*<")
    pos = 0
    while True:
        match = pattern.search(text, pos)
        if not match:
            return
        start = match.end()
        depth = 1
        j = start
        while j < len(text) and depth:
            if text[j] == "<":
                depth += 1
            elif text[j] == ">":
                depth -= 1
            j += 1
        yield match.group(1), match.group(2), text[start : j - 1]
        pos = j


@lru_cache(maxsize=1)
def load_encodings() -> dict[str, dict[str, Any]]:
    if not TD_PATH.exists():
        return {}
    text = TD_PATH.read_text(encoding="utf-8")
    table: dict[str, dict[str, Any]] = {}
    for _def_name, cls, argblob in iter_defs(text):
        builder = LAYOUTS.get(cls)
        if not builder:
            continue
        args = split_args(argblob)
        quoted = [a.strip('"') for a in args if a.startswith('"') and a.endswith('"')]
        mnemonic = quoted[0].upper() if quoted else None
        if not mnemonic:
            continue
        try:
            enc = builder(args)
        except (IndexError, ValueError, TypeError):
            continue
        enc["mnemonic"] = mnemonic
        table[mnemonic] = enc
    return table


def encoding_for(mnemonic: str) -> dict[str, Any] | None:
    return load_encodings().get(mnemonic.upper())
