# Graph Report - docs  (2026-12-23)

## Corpus Check
- 7 files · ~3,084 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 21 nodes · 27 edges · 5 communities (4 shown, 1 thin omitted)
- Extraction: 100% EXTRACTED · 0% INFERRED · 0% AMBIGUOUS
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4

## God Nodes (most connected - your core abstractions)

## Surprising Connections (you probably didn't know these)
- `Tauri v2 Rust Shell (lib.rs)` --spawns_and_manages--> `FastAPI Sidecar Engine (api.py :8765)`  [EXTRACTED]
  docs/03-frontend.md → docs/02-backend-engine.md
- `Automated Verification & Smoke Tests` --verifies_approval_gate--> `JobManager Pipeline (pipeline.py)`  [EXTRACTED]
  docs/06-verification.md → docs/02-backend-engine.md
- `React + TS + Tailwind UI` --calls_http_loopback--> `FastAPI Sidecar Engine (api.py :8765)`  [EXTRACTED]
  docs/03-frontend.md → docs/02-backend-engine.md
- `PyInstaller Onedir Sidecar (engine-dist)` --bundles_sidecar--> `FastAPI Sidecar Engine (api.py :8765)`  [EXTRACTED]
  docs/05-packaging.md → docs/02-backend-engine.md
- `JobManager Pipeline (pipeline.py)` --implements--> `One-Video-First Approval Gate`  [EXTRACTED]
  docs/02-backend-engine.md → docs/04-test-run-gate.md

## Communities (5 total, 1 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.33
Nodes (6): Managed llama-server (Qwen4/Engram/MTP), React + TS + Tailwind UI, SRT Subtitle Editor Modal, SubtitleGen Desktop App, Tauri v2 Rust Shell (lib.rs), Local LLM Translator (translator.py)

### Community 1 - "Community 1"
Cohesion: 0.50
Nodes (5): User & System Audit Log (audit.py), Download Consent Gate (consent.py), FastAPI Sidecar Engine (api.py :8765), Offline Network Guard (netguard.py), Video Scanner (scanner.py)

### Community 2 - "Community 2"
Cohesion: 0.50
Nodes (4): One-Video-First Approval Gate, Per-Folder Mini-DB & Checkpoints (folderdb.py), JobManager Pipeline (pipeline.py), UTF-8 SRT Renderer (srt.py)

### Community 3 - "Community 3"
Cohesion: 0.67
Nodes (4): Speech-to-Text ASR (asr.py), NVIDIA CUDA / DirectML / Metal Acceleration, FFmpeg Media Extractor (ffmpeg.py), Hardcoded Subtitle OCR (ocr.py)

## Knowledge Gaps
- **6 isolated node(s):** `One-Video-First Approval Gate`, `Video Scanner (scanner.py)`, `Managed llama-server (Qwen4/Engram/MTP)`, `UTF-8 SRT Renderer (srt.py)`, `User & System Audit Log (audit.py)` (+1 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 6 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **1 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `JobManager Pipeline (pipeline.py)` connect `Community 2` to `Community 0`, `Community 1`, `Community 3`, `Community 4`?**
  _High betweenness centrality (0.600) - this node is a cross-community bridge._
- **What connects `One-Video-First Approval Gate`, `Video Scanner (scanner.py)`, `Managed llama-server (Qwen4/Engram/MTP)` to the rest of the system?**
  _6 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Why does `FastAPI Sidecar Engine (api.py :8765)` connect `Community 1` to `Community 0`, `Community 2`, `Community 4`?**
  _High betweenness centrality (0.560) - this node is a cross-community bridge._
- **Why does `Local LLM Translator (translator.py)` connect `Community 0` to `Community 2`?**
  _High betweenness centrality (0.146) - this node is a cross-community bridge._