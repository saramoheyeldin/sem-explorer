"""Structured filters plus a natural-language query layer for the P knowledge base."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from functools import lru_cache
from typing import Any

from .extract import KB_PATH, extract, write_kb

BOOL_FIELDS = (
    "saturating",
    "averaging",
    "rounding",
    "widening",
    "narrowing",
    "accumulating",
    "q_format",
    "scalar_second_operand",
    "crossed_operands",
    "register_pair",
    "double_wide",
    "has_immediate",
    "lane_select",
    "uses_vxsat",
    "packed",
)

OPERATION_ALIASES = {
    "add": "add",
    "adds": "add",
    "addition": "add",
    "sub": "sub",
    "subtract": "sub",
    "subtraction": "sub",
    "mul": "multiply",
    "mult": "multiply",
    "multiply": "multiply",
    "multiplication": "multiply",
    "mac": "multiply_accumulate",
    "multiply-accumulate": "multiply_accumulate",
    "multiply accumulate": "multiply_accumulate",
    "dot": "dot_product",
    "dot-product": "dot_product",
    "dot product": "dot_product",
    "shift": "shift",
    "shifts": "shift",
    "clip": "saturate_clip",
    "clipping": "saturate_clip",
    "saturate": "saturate_clip",
    "saturation": "saturate_clip",
    "compare": "compare",
    "comparison": "compare",
    "permute": "permute_pack",
    "pack": "permute_pack",
    "zip": "permute_pack",
    "unzip": "permute_pack",
    "abs": "abs_diff",
    "absolute": "abs_diff",
    "difference": "abs_diff",
    "reduction": "horizontal_reduction",
    "horizontal": "horizontal_reduction",
    "predsum": "horizontal_reduction",
    "shift-add": "shift_add",
    "count": "count",
    "clz": "count",
    "cls": "count",
    "immediate": "load_immediate",
    "min": "minmax",
    "max": "minmax",
    "minimum": "minmax",
    "maximum": "minmax",
    "add-sub": "add_sub",
    "addsub": "add_sub",
    "sign-extend": "sign_extend",
    "sign extend": "sign_extend",
    "sext": "sign_extend",
}

WIDTH_ALIASES = {
    "byte": 8,
    "bytes": 8,
    "8-bit": 8,
    "8 bit": 8,
    "8b": 8,
    "half": 16,
    "halfword": 16,
    "halfwords": 16,
    "16-bit": 16,
    "16 bit": 16,
    "16b": 16,
    "word": 32,
    "words": 32,
    "32-bit": 32,
    "32 bit": 32,
    "32b": 32,
    "64-bit": 64,
    "64 bit": 64,
}


@lru_cache(maxsize=1)
def load_kb() -> dict:
    if not KB_PATH.exists():
        write_kb(extract())
    return json.loads(KB_PATH.read_text(encoding="utf-8"))


def reload_kb() -> dict:
    load_kb.cache_clear()
    return load_kb()


def match_instruction(inst: dict, filters: dict[str, Any]) -> bool:
    text = (filters.get("text") or "").strip().lower()
    if text:
        blob = f"{inst['mnemonic']} {inst['description']} {inst['operation_type']}".lower()
        if text not in blob and text not in inst["mnemonic"].lower():
            return False

    xlen = filters.get("xlen")
    if xlen and xlen not in {"all", None}:
        if xlen == "both":
            if inst["xlen"] != "both":
                return False
        elif inst["xlen"] not in {xlen, "both"}:
            return False

    op = filters.get("operation_type")
    if op:
        wanted = op if isinstance(op, list) else [op]
        if inst["operation_type"] not in wanted:
            return False

    width = filters.get("element_width_bits")
    if width not in (None, "", []):
        wanted_w = width if isinstance(width, list) else [width]
        wanted_w = [int(w) for w in wanted_w]
        if inst["element_width_bits"] not in wanted_w:
            return False

    signedness = filters.get("signedness")
    if signedness:
        if inst["signedness"] != signedness:
            return False

    privilege = filters.get("privilege")
    if privilege and inst["privilege"] != privilege:
        return False

    exception_behavior = filters.get("exception_behavior")
    if exception_behavior and inst["exception_behavior"] != exception_behavior:
        return False

    for field in BOOL_FIELDS:
        value = filters.get(field)
        if value is None or value == "":
            continue
        if bool(inst.get(field)) != bool(value):
            return False
    return True


def search(filters: dict[str, Any] | None = None) -> list[dict]:
    filters = filters or {}
    return [inst for inst in load_kb()["instructions"] if match_instruction(inst, filters)]


def parse_boolish(query: str, positive: tuple[str, ...], negative: tuple[str, ...] = ()) -> bool | None:
    q = query.lower()
    for phrase in negative:
        if phrase in q:
            return False
    for phrase in positive:
        if phrase in q:
            return True
    return None


def parse_natural_language(query: str) -> dict[str, Any]:
    q = query.lower()
    filters: dict[str, Any] = {}

    if re.search(r"\brv32\b", q):
        filters["xlen"] = "RV32"
    elif re.search(r"\brv64\b", q):
        filters["xlen"] = "RV64"

    for phrase, width in WIDTH_ALIASES.items():
        if phrase in q:
            filters["element_width_bits"] = width
            break

    # Prefer more specific operation phrases first.
    for phrase, op in sorted(OPERATION_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(phrase)}\b", q):
            filters["operation_type"] = op
            break

    sat = parse_boolish(
        q,
        ("saturating", "saturate", "saturation", "vxsat"),
        ("non-saturating", "without saturation", "no saturation", "does not saturate"),
    )
    if sat is not None:
        if "vxsat" in q:
            filters["uses_vxsat"] = sat if sat is True else False
        filters["saturating"] = sat
        if "vxsat" in q:
            filters["uses_vxsat"] = True if sat else False

    rnd = parse_boolish(q, ("rounding", "rounded"), ("without rounding", "no rounding"))
    if rnd is not None:
        filters["rounding"] = rnd

    wid = parse_boolish(q, ("widening", "widen"), ("non-widening",))
    if wid is not None:
        filters["widening"] = wid

    nar = parse_boolish(q, ("narrowing", "narrow", "clip"), ("non-narrowing",))
    if nar is not None and "clip" in q:
        filters["narrowing"] = True
        filters["operation_type"] = "saturate_clip"
    elif nar is not None:
        filters["narrowing"] = nar

    acc = parse_boolish(q, ("accumulat", "mac"), ())
    if acc:
        filters["accumulating"] = True

    if "average" in q or "averaging" in q:
        filters["averaging"] = True
    if "q-format" in q or "q format" in q or re.search(r"\bq15\b|\bq31\b|\bfractional\b", q):
        filters["q_format"] = True
    if "register pair" in q or "even-odd" in q or "even odd" in q:
        filters["register_pair"] = True
    if "scalar" in q:
        filters["scalar_second_operand"] = True
    if "crossed" in q or "cross-lane" in q:
        filters["crossed_operands"] = True
    if "unsigned" in q and "signed" not in q.replace("unsigned", ""):
        filters["signedness"] = "unsigned"
    elif re.search(r"\bmixed\b|signed-unsigned|signed/unsigned", q):
        filters["signedness"] = "mixed"
    elif re.search(r"\bsigned\b", q) and "unsigned" not in q:
        filters["signedness"] = "signed"
    if "immediate" in q or re.search(r"\bimm\b", q):
        filters["has_immediate"] = True
    if "unprivileged" in q or "user mode" in q or "u-mode" in q:
        filters["privilege"] = "unprivileged"
    if "exception" in q or "trap" in q:
        filters["exception_behavior"] = "none"

    mnemonic = re.search(r"\b([A-Z]{2,}[A-Z0-9]*(?:\.[A-Z0-9]+)*)\b", query)
    reserved = {"RV32", "RV64", "SIMD", "DSP", "XLEN", "ISA", "CSR", "RISC"}
    if mnemonic and mnemonic.group(1) not in reserved:
        filters["text"] = mnemonic.group(1)
    elif not filters:
        filters["text"] = query.strip()

    return filters


def llm_filters(query: str) -> dict[str, Any] | None:
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("SEMANTIC_EXPLORER_API_KEY")
    if not api_key:
        return None
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    schema_hint = {
        "operation_type": list(OPERATION_ALIASES.values()),
        "element_width_bits": [8, 16, 32, 64],
        "xlen": ["RV32", "RV64", "both"],
        "signedness": ["signed", "unsigned", "mixed"],
        "bool_fields": list(BOOL_FIELDS),
        "privilege": "unprivileged",
        "exception_behavior": "none",
        "text": "optional mnemonic substring",
    }
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Convert an engineer's question about the RISC-V P (Packed SIMD/DSP) "
                    "extension into JSON filters. Use only known keys. Omit unknown constraints. "
                    "Return JSON only. Schema hint: " + json.dumps(schema_hint)
                ),
            },
            {"role": "user", "content": query},
        ],
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            return None
        parsed = json.loads(match.group(0))
        return {k: v for k, v in parsed.items() if v not in (None, "", [])}
    except (urllib.error.URLError, KeyError, json.JSONDecodeError, TimeoutError):
        return None


def summarize(query: str, filters: dict[str, Any], matches: list[dict], source: str) -> str:
    if not matches:
        return (
            f"No Base P instructions in this subset match “{query}”. "
            "Try a broader property such as element width, saturating, or operation type."
        )
    shown = ", ".join(m["mnemonic"] for m in matches[:8])
    extra = f" and {len(matches) - 8} more" if len(matches) > 8 else ""
    traits = []
    for key, value in filters.items():
        if key == "text":
            continue
        traits.append(f"{key.replace('_', ' ')}={value}")
    trait_txt = f" Filters: {', '.join(traits)}." if traits else ""
    vxsat = sum(1 for m in matches if m["uses_vxsat"])
    sat = sum(1 for m in matches if m["saturating"])
    return (
        f"Found {len(matches)} instruction(s) in the Hauser Base P subset.{trait_txt} "
        f"{sat} saturating, {vxsat} write vxsat. "
        f"Examples: {shown}{extra}. "
        f"(Query interpretation: {source}.)"
    )


def ask(query: str) -> dict[str, Any]:
    source = "rules"
    filters = parse_natural_language(query)
    llm = llm_filters(query)
    if llm:
        # LLM constraints win when present; keep rule-based mnemonic text if LLM omitted it.
        merged = dict(filters)
        merged.update(llm)
        filters = merged
        source = "llm"
    matches = search(filters)
    return {
        "query": query,
        "source": source,
        "filters": filters,
        "answer": summarize(query, filters, matches, source),
        "matches": matches,
        "count": len(matches),
    }


def stats() -> dict[str, Any]:
    kb = load_kb()
    insts = kb["instructions"]
    def count(pred) -> int:
        return sum(1 for i in insts if pred(i))

    by_op: dict[str, int] = {}
    by_width: dict[str, int] = {}
    for inst in insts:
        by_op[inst["operation_type"]] = by_op.get(inst["operation_type"], 0) + 1
        key = str(inst["element_width_bits"] or "XLEN")
        by_width[key] = by_width.get(key, 0) + 1
    return {
        "meta": kb["meta"],
        "counts": {
            "instructions": len(insts),
            "saturating": count(lambda i: i["saturating"]),
            "uses_vxsat": count(lambda i: i["uses_vxsat"]),
            "rounding": count(lambda i: i["rounding"]),
            "widening": count(lambda i: i["widening"]),
            "narrowing": count(lambda i: i["narrowing"]),
            "accumulating": count(lambda i: i["accumulating"]),
            "register_pair": count(lambda i: i["register_pair"]),
            "rv32_only": count(lambda i: i["xlen"] == "RV32"),
            "rv64_only": count(lambda i: i["xlen"] == "RV64"),
            "both_xlen": count(lambda i: i["xlen"] == "both"),
        },
        "by_operation_type": dict(sorted(by_op.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_element_width": by_width,
        "facets": kb["facets"],
    }
