"""QuestVector — local-first career navigation & flight deck platform.

This package is the Python desktop implementation (docs/PRD.md section 1,
ADR-0001, ADR-0016). The original design spec described a browser/React/
Rust-Wasm application, which has no direct Python equivalent, so this package
reimplements the portable core logic (Markdown AST parsing, the Micro-Diff
Matching Engine, YAML mission-template validation, PDF/DOCX export, an
encrypted local vault, and an LLM narrative integration) plus a ``qv`` CLI and
a pywebview desktop shell themed to the "Tactical Ops Flight Deck" brand
(ADR-0017).
"""

from __future__ import annotations

__version__ = "1.2.0"
