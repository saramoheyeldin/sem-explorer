"""Parse John Hauser's Base P Sail notes and infer architectural properties."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from .encodings import encoding_for

ROOT = Path(__file__).resolve().parent.parent
SOURCE_CANDIDATES = [
    ROOT / "data" / "RVP-baseInstrs-Sail-020.txt",
    ROOT / "SailCode.txt.txt",
    ROOT / "SailCode.txt",
]
KB_PATH = ROOT / "data" / "instructions.json"

NAME = r"[A-Z][A-Z0-9]*(?:\.[A-Z0-9]+)*"
HEADER_START = re.compile(
    rf"^(?:(RV32|RV64)\s+)?{NAME}(?:\s*,\s*{NAME})*\s*(,|:)\s*$"
)
HEADER_CONT = re.compile(
    rf"^ {NAME}(?:\s*,\s*{NAME})*\s*(,|:)\s*$"
)
SECTION_BREAK = re.compile(r"^-{8,}\s*$")

# Longest-first so PMHACC matches before PADD-like fragments.
OP_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"PREDSUM"), "horizontal_reduction"),
    (re.compile(r"(PMHACC|PMHRACC|PMACC|PWMACC|MHACC|MHRACC|MACC|MQACC|MQRACC|MQWACC|MQRWACC|PMQWACC|PMQRWACC|WACC|WMACCSU)"), "multiply_accumulate"),
    (re.compile(r"(PMUL|PWMUL|MULHR|MULH|MULSU|MULU|MUL|WMUL)"), "multiply"),
    (re.compile(r"(PM2WADD|PM2WSUB|PM2ADD|PM2SUB|PM4ADD|PMQ2ADD|PMQR2ADD)"), "dot_product"),
    (re.compile(r"(PSSH1SADD|PSH1ADD|SSH1SADD)"), "shift_add"),
    (re.compile(r"(PAAS|PASA|PSAS|PSSA|^PAS\.|^PSA\.)"), "add_sub"),
    (re.compile(r"(PMAX|PMIN)"), "minmax"),
    (re.compile(r"(PAADD|PASUB|PWADDA|PWSUBA|WADDA|WSUBA|PSADD|PSSUB|PADD|PSUB|PWADD|PWSUB|WADD|WSUB)"), "add"),
    (re.compile(r"(PNCLIP|NCLIP|SATI|USATI)"), "saturate_clip"),
    (re.compile(r"(PNSRAR|PNSRA|PNSRL|NSRAR|NSRA|NSRL|PSSHLR|PSSHL|PSSHAR|PSSHA|PSSLA|PSLL|PSRL|PSRA|PWSLL|PWSLA|WSLL|WSLA|SHLR|SHAR|SHL|SHA|SLX|SRX)"), "shift"),
    (re.compile(r"(PABD|PSABS|ABSW|ABS)"), "abs_diff"),
    (re.compile(r"(PMSEQ|PMSLT|MSEQ|MSLT)"), "compare"),
    (re.compile(r"(PPAIR|UNZIP|ZIP|REV16|MERGE|MVMN|MVM)"), "permute_pack"),
    (re.compile(r"(PSEXT|SEXT)"), "sign_extend"),
    (re.compile(r"CLS"), "count"),
    (re.compile(r"(PLUI|PLI)"), "load_immediate"),
]

# Split add vs sub after the catch-all above — handled in classify_operation().

ELEMENT_SPECS: list[tuple[re.Pattern[str], dict]] = [
    (re.compile(r"\.W\.H(00|01|11|0|1)$"), {"element_width_bits": 32, "lane_select": True}),
    (re.compile(r"\.H\.B(00|01|11|0|1)$"), {"element_width_bits": 16, "lane_select": True}),
    (re.compile(r"\.DH\.B$"), {"element_width_bits": 8, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DW\.B$"), {"element_width_bits": 8, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DW\.H$"), {"element_width_bits": 16, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.W\.B$"), {"element_width_bits": 8}),
    (re.compile(r"\.W\.H$"), {"element_width_bits": 16}),
    (re.compile(r"\.H\.B$"), {"element_width_bits": 8}),
    (re.compile(r"\.W(00|01|11)$"), {"element_width_bits": 32, "lane_select": True}),
    (re.compile(r"\.H(00|01|11|0|1)$"), {"element_width_bits": 16, "lane_select": True}),
    (re.compile(r"\.B(00|01|11|0|1)$"), {"element_width_bits": 8, "lane_select": True}),
    (re.compile(r"\.DBS$"), {"element_width_bits": 8, "scalar_second_operand": True, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DHS$"), {"element_width_bits": 16, "scalar_second_operand": True, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DWS$"), {"element_width_bits": 32, "scalar_second_operand": True, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DB$"), {"element_width_bits": 8, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DHX$"), {"element_width_bits": 16, "register_pair": True, "double_wide": True, "crossed_operands": True}),
    (re.compile(r"\.DH$"), {"element_width_bits": 16, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.DW$"), {"element_width_bits": 32, "register_pair": True, "double_wide": True}),
    (re.compile(r"\.BS$"), {"element_width_bits": 8, "scalar_second_operand": True}),
    (re.compile(r"\.HS$"), {"element_width_bits": 16, "scalar_second_operand": True}),
    (re.compile(r"\.WS$"), {"element_width_bits": 32, "scalar_second_operand": True}),
    (re.compile(r"\.HX$"), {"element_width_bits": 16, "crossed_operands": True}),
    (re.compile(r"\.WX$"), {"element_width_bits": 32, "crossed_operands": True}),
    (re.compile(r"\.B$"), {"element_width_bits": 8}),
    (re.compile(r"\.H$"), {"element_width_bits": 16}),
    (re.compile(r"\.W$"), {"element_width_bits": 32}),
]


@dataclass
class Instruction:
    id: str
    mnemonic: str
    extension: str = "P"
    subset: str = "Base P"
    spec_version: str = "020"
    xlen: str = "both"
    operation_type: str = "misc"
    element_width_bits: int | None = None
    packed: bool = False
    signedness: str = "signed"
    saturating: bool = False
    averaging: bool = False
    rounding: bool = False
    widening: bool = False
    narrowing: bool = False
    accumulating: bool = False
    q_format: bool = False
    scalar_second_operand: bool = False
    crossed_operands: bool = False
    register_pair: bool = False
    double_wide: bool = False
    has_immediate: bool = False
    lane_select: bool = False
    uses_vxsat: bool = False
    privilege: str = "unprivileged"
    exception_behavior: str = "none"
    side_effects: list[str] = field(default_factory=list)
    operands: list[str] = field(default_factory=list)
    description: str = ""
    semantics_kind: str = "sail"
    sail: str = ""
    source_file: str = "RVP-baseInstrs-Sail-020.txt"
    source_line_start: int = 0
    source_line_end: int = 0
    encoding: dict | None = None


def find_source() -> Path:
    for path in SOURCE_CANDIDATES:
        if path.exists():
            return path
    raise FileNotFoundError(
        "Could not find Hauser Sail notes. Expected data/RVP-baseInstrs-Sail-020.txt"
    )


def parse_header_block(header_text: str) -> tuple[str, list[str]]:
    text = " ".join(line.strip() for line in header_text.strip().splitlines())
    text = text.rstrip(":").strip()
    xlen = "both"
    if text.startswith("RV32 "):
        xlen, text = "RV32", text[5:]
    elif text.startswith("RV64 "):
        xlen, text = "RV64", text[5:]
    names = [part.strip() for part in text.split(",") if part.strip()]
    return xlen, names


def split_instructions(text: str) -> list[dict]:
    lines = text.splitlines()
    blocks: list[dict] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not HEADER_START.match(line):
            i += 1
            continue
        header_lines = [line]
        start = i + 1
        while not header_lines[-1].rstrip().endswith(":"):
            i += 1
            if i >= n or not HEADER_CONT.match(lines[i]):
                break
            header_lines.append(lines[i])
        if not header_lines[-1].rstrip().endswith(":"):
            i = start
            continue
        i += 1
        body_start = i
        body: list[str] = []
        while i < n and not HEADER_START.match(lines[i]) and not SECTION_BREAK.match(lines[i]):
            body.append(lines[i])
            i += 1
        xlen, names = parse_header_block("\n".join(header_lines))
        sail = "\n".join(body).strip("\n")
        blocks.append(
            {
                "xlen": xlen,
                "names": names,
                "sail": sail.strip(),
                "line_start": start,
                "line_end": i,
            }
        )
    return blocks


def stem_and_element(mnemonic: str) -> tuple[str, dict]:
    attrs: dict = {
        "element_width_bits": None,
        "scalar_second_operand": False,
        "register_pair": False,
        "double_wide": False,
        "crossed_operands": False,
        "lane_select": False,
    }
    stem = mnemonic
    for pattern, extra in ELEMENT_SPECS:
        if pattern.search(mnemonic):
            attrs.update(extra)
            stem = pattern.sub("", mnemonic)
            break
    return stem, attrs


def classify_operation(stem: str, mnemonic: str) -> str:
    blob = f"{stem}.{mnemonic}"
    if re.search(r"PSUB|PSSUB|PASUB|PWSUB|WSUB|PM2SUB", mnemonic):
        if re.search(r"PM2SUB", mnemonic):
            return "dot_product"
        return "sub"
    if re.search(r"PADD|PSADD|PAADD|PWADD|WADD|PREDSUM|PSH1ADD|PSSH1SADD|SSH1SADD", mnemonic) and not re.search(
        r"PM2ADD|PM4ADD|PMQ2ADD|ACC", mnemonic
    ):
        if "PREDSUM" in mnemonic:
            return "horizontal_reduction"
        if re.search(r"SH1ADD|SSH1SADD", mnemonic):
            return "shift_add"
        return "add"
    for pattern, op in OP_PATTERNS:
        if pattern.search(stem) or pattern.search(mnemonic):
            return op
    return "misc"


def infer_from_name(mnemonic: str) -> dict:
    stem, attrs = stem_and_element(mnemonic)
    packed = stem.startswith("P") or mnemonic.startswith("P")
    unsigned = bool(re.search(r"(U$|U\.|CLIPU|CLIPIU|CLIPRU|ADDU|SUBU|MULU|MACCU|PREDSUMU|ABDU|USATI)", mnemonic))
    mixed = bool(re.search(r"SU($|\.|ACC|MUL)", mnemonic)) and not unsigned
    if mixed:
        signedness = "mixed"
    elif unsigned:
        signedness = "unsigned"
    else:
        signedness = "signed"

    averaging = bool(re.search(r"(PAADD|PASUB|PAAS|PASA|PAS\.|PSA\.)", mnemonic))
    saturating = bool(
        re.search(
            r"(PSADD|PSSUB|PSABS|PSSH|SSH1SADD|SATI|USATI|NCLIP|PNCLIP|MULQR|MQACC|MQRACC|PMQ)",
            mnemonic,
        )
    )
    rounding = bool(re.search(r"(RACC|RSU|RU$|QR|SRAR|CLIPR|SHLR|SHAR|SSHLR|SSHAR|WSLA|PWSLA)", mnemonic))
    widening = bool(re.search(r"(^W|PW|PM2W|PMQW|WMUL|WACC|WZIP)", mnemonic))
    narrowing = bool(re.search(r"(PNCLIP|PNSR|NCLIP|NSR)", mnemonic))
    accumulating = bool(re.search(r"(ACC|ADDA|SUBA|ADDAU|SUBAU|ADDASU)", mnemonic))
    q_format = bool(re.search(r"(MULQ|MQACC|MQR|PMQ|MQW)", mnemonic))
    has_immediate = bool(re.search(r"(I$|I\.|SATI|USATI|PLI|PLUI)", stem)) or bool(
        re.search(r"(SLLI|SLAI|SRLI|SRAI|CLIPI|SATI)", mnemonic)
    )

    operation_type = classify_operation(stem, mnemonic)
    if operation_type == "add" and re.search(r"SUB", mnemonic) and "ADD" not in mnemonic.split(".")[0]:
        operation_type = "sub"

    return {
        **attrs,
        "packed": packed,
        "signedness": signedness,
        "averaging": averaging,
        "saturating": saturating,
        "rounding": rounding,
        "widening": widening,
        "narrowing": narrowing,
        "accumulating": accumulating,
        "q_format": q_format,
        "has_immediate": has_immediate,
        "operation_type": operation_type,
        "stem": stem,
    }


def infer_from_sail(sail: str) -> dict:
    uses_vxsat = "vxsat" in sail
    register_pair = bool(re.search(r"\b(rd_p|rs1_p|rs2_p)\b", sail))
    has_immediate = "w_uimm" in sail or has_immediate_operands(sail)
    accumulating = bool(re.search(r"\b(din|X\(rd\)|X\(rd_p)", sail)) and bool(
        re.search(r"\b(din|X\(rd\))", sail)
    )
    rounding = uses_rounding(sail)
    operands = infer_operands(sail)
    if "is the same as two instructions" in sail or "The function of" in sail:
        semantics_kind = "equivalent_to"
    elif re.search(r"\blet\b|\bX\(", sail):
        semantics_kind = "sail"
    elif sail.strip():
        semantics_kind = "note"
    else:
        semantics_kind = "undocumented"
    return {
        "uses_vxsat": uses_vxsat,
        "register_pair": register_pair,
        "has_immediate": has_immediate,
        "accumulating_hint": accumulating,
        "rounding_hint": rounding,
        "operands": operands,
        "semantics_kind": semantics_kind,
    }


def has_immediate_operands(sail: str) -> bool:
    return bool(re.search(r"\bimm\b", sail)) and "two instructions" in sail


def uses_rounding(sail: str) -> bool:
    if "2^" in sail or " + 1)" in sail or "(shx + 1)" in sail:
        return True
    return "round_" in sail


def infer_operands(sail: str) -> list[str]:
    ops: list[str] = []
    if re.search(r"\bX\(rd\)|\brd\b", sail):
        ops.append("rd")
    if re.search(r"\brd_p\b", sail):
        ops.append("rd_p")
    if re.search(r"\bX\(rs1\)|\brs1\b", sail):
        ops.append("rs1")
    if re.search(r"\brs1_p\b", sail):
        ops.append("rs1_p")
    if re.search(r"\bX\(rs2\)|\brs2\b", sail):
        ops.append("rs2")
    if re.search(r"\brs2_p\b", sail):
        ops.append("rs2_p")
    if "w_uimm" in sail or re.search(r"\bimm\b", sail):
        ops.append("imm")
    # Preserve order, unique
    seen: set[str] = set()
    ordered: list[str] = []
    for op in ops:
        if op not in seen:
            seen.add(op)
            ordered.append(op)
    return ordered or ["rd", "rs1", "rs2"]


def describe(inst: Instruction) -> str:
    width = f"{inst.element_width_bits}-bit" if inst.element_width_bits else "XLEN-wide"
    kind = inst.operation_type.replace("_", " ")
    packed = "packed SIMD " if inst.packed else ""
    xlen = f"{inst.xlen} " if inst.xlen != "both" else ""
    traits: list[str] = []
    if inst.signedness and inst.signedness != "signed":
        traits.append(inst.signedness)
    if inst.saturating:
        traits.append("saturating")
    if inst.averaging:
        traits.append("averaging")
    if inst.rounding:
        traits.append("rounding")
    if inst.widening:
        traits.append("widening")
    if inst.narrowing:
        traits.append("narrowing")
    if inst.accumulating:
        traits.append("accumulating")
    if inst.q_format:
        traits.append("Q-format")
    if inst.scalar_second_operand:
        traits.append("scalar second operand")
    if inst.crossed_operands:
        traits.append("crossed lanes")
    if inst.register_pair or inst.double_wide:
        traits.append("even-odd register pair")
    if inst.has_immediate:
        traits.append("immediate")
    trait_txt = f" ({', '.join(traits)})" if traits else ""
    vxsat = " Sets the vxsat sticky flag on overflow." if inst.uses_vxsat else ""
    return (
        f"{xlen}{packed}{kind} on {width} lanes{trait_txt}.{vxsat} "
        f"Unprivileged Base P operation; does not raise an architectural exception "
        f"beyond the usual illegal-instruction case if P is not implemented."
    ).strip()


def build_instruction(mnemonic: str, xlen: str, sail: str, line_start: int, line_end: int) -> Instruction:
    named = infer_from_name(mnemonic)
    from_sail = infer_from_sail(sail)
    register_pair = named["register_pair"] or from_sail["register_pair"]
    uses_vxsat = from_sail["uses_vxsat"] or (
        named["saturating"] and from_sail["semantics_kind"] == "equivalent_to"
    )
    saturating = named["saturating"] or uses_vxsat
    rounding = named["rounding"] or from_sail["rounding_hint"]
    accumulating = named["accumulating"] or (
        from_sail["accumulating_hint"] and named["operation_type"] in {"multiply_accumulate", "add", "dot_product"}
    )
    has_immediate = named["has_immediate"] or from_sail["has_immediate"]
    operands = from_sail["operands"]
    if has_immediate and "imm" not in operands:
        operands = [*operands, "imm"]
    if register_pair and not any(op.endswith("_p") for op in operands):
        operands = ["rd_p" if op == "rd" else op for op in operands] or ["rd_p", "rs1", "rs2"]

    side_effects: list[str] = []
    if uses_vxsat:
        side_effects.append("vxsat")

    inst = Instruction(
        id=f"{xlen}:{mnemonic}",
        mnemonic=mnemonic,
        xlen=xlen,
        operation_type=named["operation_type"],
        element_width_bits=named["element_width_bits"],
        packed=named["packed"],
        signedness=named["signedness"],
        saturating=saturating,
        averaging=named["averaging"],
        rounding=rounding,
        widening=named["widening"],
        narrowing=named["narrowing"],
        accumulating=accumulating,
        q_format=named["q_format"],
        scalar_second_operand=named["scalar_second_operand"],
        crossed_operands=named["crossed_operands"],
        register_pair=register_pair,
        double_wide=named["double_wide"],
        has_immediate=has_immediate,
        lane_select=named["lane_select"],
        uses_vxsat=uses_vxsat,
        side_effects=side_effects,
        operands=operands,
        semantics_kind=from_sail["semantics_kind"],
        sail=sail,
        source_line_start=line_start,
        source_line_end=line_end,
        encoding=encoding_for(mnemonic),
    )
    inst.description = describe(inst)
    return inst


def extract(source: Path | None = None) -> dict:
    source = source or find_source()
    text = source.read_text(encoding="utf-8")
    version = "020"
    version_match = re.search(r"This version \((\d+)\)", text)
    if version_match:
        version = version_match.group(1)

    instructions: list[Instruction] = []
    for block in split_instructions(text):
        for name in block["names"]:
            inst = build_instruction(
                name,
                block["xlen"],
                block["sail"],
                block["line_start"],
                block["line_end"],
            )
            inst.spec_version = version
            instructions.append(inst)

    instructions.sort(key=lambda i: (i.mnemonic, i.xlen))
    payload = {
        "meta": {
            "title": "RISC-V Base P Semantic Knowledge Base",
            "source": source.name,
            "author": "John Hauser",
            "spec_version": version,
            "extension": "P",
            "subset": "Base P instructions documented in Hauser Sail notes v020",
            "instruction_count": len(instructions),
            "privilege_note": (
                "Base P is an unprivileged (U-mode) ISA extension. "
                "Saturation is reported via the vxsat sticky flag rather than a trap."
            ),
        },
        "instructions": [asdict(i) for i in instructions],
        "facets": build_facets(instructions),
    }
    return payload


def build_facets(instructions: Iterable[Instruction]) -> dict:
    items = list(instructions)
    def unique(values: Iterable) -> list:
        seen = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen

    return {
        "operation_type": unique(i.operation_type for i in items),
        "xlen": unique(i.xlen for i in items),
        "element_width_bits": unique(i.element_width_bits for i in items),
        "signedness": unique(i.signedness for i in items),
        "privilege": ["unprivileged"],
        "exception_behavior": ["none"],
    }


def write_kb(payload: dict | None = None, dest: Path = KB_PATH) -> Path:
    payload = payload or extract()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return dest


def main() -> None:
    dest = write_kb()
    payload = json.loads(dest.read_text(encoding="utf-8"))
    print(f"Wrote {payload['meta']['instruction_count']} instructions to {dest}")
    counts: dict[str, int] = {}
    for inst in payload["instructions"]:
        counts[inst["operation_type"]] = counts.get(inst["operation_type"], 0) + 1
    for op, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {op:24} {n}")


if __name__ == "__main__":
    main()
