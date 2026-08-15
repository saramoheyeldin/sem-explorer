# RISC-V P Semantic Explorer

Prototype knowledge base and query interface for a **subset of the RISC-V P (Packed SIMD/DSP) extension**, extracted from John Hauser’s Base P Sail notes (v020, 2026 Mar 21).

The explorer turns those notes from a static document into a structured, searchable catalog. You can filter instructions by architectural properties — operation type, operand width, saturation, rounding, widening/narrowing, privilege, exception/side-effect behavior — and ask questions in ordinary English.

## What this prototype does

1. **Extracts** instruction blocks from `data/RVP-baseInstrs-Sail-020.txt` (a copy of the Hauser Sail notes in this folder).
2. **Infers** semantic properties from mnemonics and Sail bodies (`vxsat`, register pairs, immediates, rounding, and so on).
3. **Serves** a local web UI plus JSON APIs for structured search and natural-language questions.

The current knowledge base contains **449 Base P instructions** with inferred properties (operation type, element width, saturation, rounding, widening/narrowing, vxsat, register pairs, privilege, and exception/side-effect behavior).

## Run it

```powershell
cd C:\Users\smohy\Desktop\JHauser
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

If `python` is not on your PATH, use the 3.12 install directly:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m pip install -r requirements.txt
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" run.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

Rebuild the knowledge base without serving:

```powershell
python run.py --extract-only
```

## Natural-language queries

The Ask bar maps English onto the same filters the sidebar uses. Examples:

- `saturating 16-bit adds that write vxsat`
- `RV32 widening multiply-accumulate`
- `unsigned narrowing clip with rounding`
- `instructions that use even-odd register pairs`

If `OPENAI_API_KEY` (or `SEMANTIC_EXPLORER_API_KEY`) is set, the server also asks an OpenAI-compatible chat model to interpret the question. Optional: `OPENAI_BASE_URL`, `OPENAI_MODEL`. Without a key, the built-in rule interpreter is used.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/meta` | Counts and facets |
| GET | `/api/instructions` | Full knowledge base |
| GET | `/api/instructions/{id}` | One instruction |
| POST | `/api/search` | Structured filters |
| POST | `/api/ask` | Natural-language query |
| POST | `/api/rebuild` | Re-run extraction |

Privilege for this subset is **unprivileged**. These operations do not raise an architectural exception; saturation is reported through the **vxsat** sticky flag.

## Layout

```
data/RVP-baseInstrs-Sail-020.txt   source spec notes
semantic_explorer/extract.py       Sail parse + property inference
semantic_explorer/query.py         filters + NL (+ optional LLM)
semantic_explorer/server.py        FastAPI
web/                               explorer UI
```
