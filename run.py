"""Run extraction, then serve the Semantic Explorer."""

from __future__ import annotations

import argparse

import uvicorn

from semantic_explorer.extract import write_kb
from semantic_explorer.query import load_kb, reload_kb


def main() -> None:
    parser = argparse.ArgumentParser(description="RISC-V P Semantic Explorer")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--extract-only", action="store_true")
    args = parser.parse_args()

    path = write_kb()
    reload_kb()
    meta = load_kb()["meta"]
    print(f"Knowledge base: {meta['instruction_count']} instructions from {meta['source']}")
    print(f"Wrote {path}")
    if args.extract_only:
        return
    print(f"Open http://{args.host}:{args.port}")
    uvicorn.run("semantic_explorer.server:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
