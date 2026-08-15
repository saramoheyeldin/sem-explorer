"""HTTP API and static UI for the RISC-V P Semantic Explorer."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .extract import extract, write_kb
from .query import ask, load_kb, reload_kb, search, stats
from .simulate import SimulateError, compare_instructions, overflow_example, perform

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

app = FastAPI(
    title="RISC-V P Semantic Explorer",
    version="0.1.0",
    description="Searchable architectural knowledge base for a subset of the RISC-V P extension.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class SearchBody(BaseModel):
    text: str | None = None
    xlen: str | None = None
    operation_type: str | list[str] | None = None
    element_width_bits: int | list[int] | None = None
    signedness: str | None = None
    privilege: str | None = None
    exception_behavior: str | None = None
    saturating: bool | None = None
    averaging: bool | None = None
    rounding: bool | None = None
    widening: bool | None = None
    narrowing: bool | None = None
    accumulating: bool | None = None
    q_format: bool | None = None
    scalar_second_operand: bool | None = None
    crossed_operands: bool | None = None
    register_pair: bool | None = None
    double_wide: bool | None = None
    has_immediate: bool | None = None
    uses_vxsat: bool | None = None
    packed: bool | None = None
    lane_select: bool | None = None


class AskBody(BaseModel):
    query: str = Field(min_length=1)


class PerformBody(BaseModel):
    id: str = Field(min_length=1)
    rs1: str = "0"
    rs2: str = "0"
    rd: str = "0"
    xlen: int | None = None


class CompareBody(BaseModel):
    a: str = Field(min_length=1)
    b: str = Field(min_length=1)
    rs1: str = "0"
    rs2: str = "0"
    rd: str = "0"
    xlen: int | None = None


class ExampleBody(BaseModel):
    id: str = Field(min_length=1)
    xlen: int | None = None


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "instructions": load_kb()["meta"]["instruction_count"]}


@app.get("/api/meta")
def meta() -> dict:
    return stats()


@app.get("/api/instructions")
def list_instructions() -> dict:
    kb = load_kb()
    return {"meta": kb["meta"], "instructions": kb["instructions"]}


@app.get("/api/instructions/{inst_id:path}")
def get_instruction(inst_id: str) -> dict:
    for inst in load_kb()["instructions"]:
        if inst["id"] == inst_id or inst["mnemonic"].lower() == inst_id.lower():
            return inst
    raise HTTPException(status_code=404, detail=f"Unknown instruction {inst_id}")


@app.post("/api/search")
def api_search(body: SearchBody) -> dict:
    filters = {k: v for k, v in body.model_dump().items() if v is not None}
    matches = search(filters)
    return {"filters": filters, "count": len(matches), "matches": matches}


@app.post("/api/ask")
def api_ask(body: AskBody) -> dict:
    return ask(body.query)


@app.post("/api/perform")
def api_perform(body: PerformBody) -> dict:
    try:
        return perform(body.id, body.rs1, body.rs2, body.rd, body.xlen)
    except SimulateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Bad register value: {exc}") from exc


@app.post("/api/compare")
def api_compare(body: CompareBody) -> dict:
    try:
        return compare_instructions(body.a, body.b, body.rs1, body.rs2, body.rd, body.xlen)
    except SimulateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Bad register value: {exc}") from exc


@app.post("/api/example/overflow")
def api_overflow(body: ExampleBody) -> dict:
    try:
        return overflow_example(body.id, body.xlen)
    except SimulateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/rebuild")
def api_rebuild() -> dict:
    write_kb(extract())
    kb = reload_kb()
    return {"rebuilt": True, "instruction_count": kb["meta"]["instruction_count"]}


if WEB.exists():
    app.mount("/", StaticFiles(directory=str(WEB), html=True), name="web")
