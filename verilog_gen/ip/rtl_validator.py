"""
Static Verilog-2001 compliance validator.

Scans generated RTL for SystemVerilog constructs that are compile errors under
iverilog in Verilog-2001 mode.  Runs *before* sending to the compiler so the
LLM gets targeted line-level feedback in a cheap pre-compile repair loop
instead of waiting for a full iverilog invocation.

Usage::

    from verilog_gen.ip.rtl_validator import validate_verilog2001, violations_to_feedback

    violations = validate_verilog2001(dut_code)
    if violations:
        feedback = violations_to_feedback(violations)
        # feed `feedback` into RTL repair prompt
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Set, Tuple


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class RTLViolation:
    """A single detected Verilog-2001 compliance violation."""

    line_no: int    # 1-based; -1 for cross-checks that span multiple lines
    construct: str  # short name, e.g. ``"always_ff"``, ``"assign driving reg"``
    line_text: str  # the offending source line (stripped of leading whitespace)
    fix: str        # concise replacement hint for the LLM


# ── Forbidden line-level patterns ─────────────────────────────────────────────
# Each entry: (compiled_regex, construct_name, fix_hint)
# Patterns are checked after stripping // line comments.

_RAW_LINE_PATTERNS: List[Tuple[str, str, str]] = [
    # SystemVerilog type keywords
    (r"\blogic\b",                   "logic type",        "replace with wire or reg"),
    (r"\bbyte\b",                    "byte type",         "replace with reg [7:0]"),
    (r"\bshortint\b",                "shortint type",     "replace with reg [15:0]"),
    (r"\blongint\b",                 "longint type",      "replace with reg [63:0]"),
    # 'bit' is tricky: match as type declaration but not in expressions like 1'b0
    (r"\bbit\b(?!\s*['\[])",         "bit type",          "replace with reg"),
    # int as type (not 'integer')
    (r"\bint\b(?!eger)(?!\s*\()",    "int type",          "replace with integer or reg [31:0]"),
    # SystemVerilog always variants
    (r"\balways_ff\b",               "always_ff",         "use always @(posedge clk or negedge rst_n)"),
    (r"\balways_comb\b",             "always_comb",       "use always @(*)"),
    (r"\balways_latch\b",            "always_latch",      "use always @(*)"),
    # SystemVerilog case variants
    (r"\bunique\s+case\b",           "unique case",       "use plain case"),
    (r"\bpriority\s+case\b",         "priority case",     "use plain case"),
    # Increment / decrement operators
    (r"[A-Za-z_]\w*\s*\+\+\s*;",    "++ operator",       "use i = i + 1"),
    (r"[A-Za-z_]\w*\s*--\s*;",      "-- operator",       "use i = i - 1"),
    # For loop with inline type declaration
    (r"\bfor\s*\(\s*(?:int(?:eger)?|logic|reg|bit)\s+\w",
     "for(type var=...)",
     "declare the loop variable (integer i;) at module level; then for(i=0;...)"),
    # SystemVerilog structural keywords
    (r"\binterface\b",               "interface",         "not valid in Verilog-2001"),
    (r"\bmodport\b",                 "modport",           "not valid in Verilog-2001"),
    (r"\benum\b",                    "enum",              "use localparam state encoding instead"),
    (r"\bstruct\b(?!\s*\()",         "struct",            "use separate reg declarations"),
    (r"\bimport\b\s+\w+::",          "package import",    "not valid in Verilog-2001"),
    (r"\bautomatic\b",               "automatic",         "not needed in Verilog-2001"),
    (r"\bforeach\b",                 "foreach",           "use a for loop with an integer index"),
    (r"\bvoid\b",                    "void return type",  "Verilog-2001 tasks have no return type"),
    (r"\bstring\b",                  "string type",       "not valid in Verilog-2001"),
    (r"\$cast\b",                    "$cast",             "not valid in Verilog-2001"),
]

_LINE_PATTERNS: List[Tuple[re.Pattern, str, str]] = [
    (re.compile(p), c, f) for p, c, f in _RAW_LINE_PATTERNS
]


# ── Main validation function ──────────────────────────────────────────────────

def validate_verilog2001(rtl_code: str) -> List[RTLViolation]:
    """
    Scan *rtl_code* for Verilog-2001 compliance violations.

    Performs two passes:

    1. **Line-level regex scan** — detects forbidden keywords and operators.
    2. **Assign→reg cross-check** — detects ``assign X = ...`` where ``X`` is
       declared as ``reg`` (compile error in Verilog-2001).

    Returns a deduplicated list of :class:`RTLViolation` objects sorted by
    line number.  An empty list means no violations were detected.
    """
    lines = rtl_code.splitlines()
    violations: List[RTLViolation] = []

    # ── Pass 1: per-line pattern matching ────────────────────────────────────
    for lineno, raw_line in enumerate(lines, start=1):
        # Strip single-line comment before matching
        clean = re.sub(r"//.*", "", raw_line).strip()
        if not clean:
            continue
        for pattern, construct, fix in _LINE_PATTERNS:
            if pattern.search(clean):
                violations.append(RTLViolation(
                    line_no=lineno,
                    construct=construct,
                    line_text=raw_line.strip(),
                    fix=fix,
                ))
                break  # report at most one violation per line

    # ── Pass 2: assign → reg cross-check ─────────────────────────────────────
    reg_names = _extract_reg_names(lines)

    for lineno, raw_line in enumerate(lines, start=1):
        clean = re.sub(r"//.*", "", raw_line).strip()
        # Match: assign <name> = ... or assign <name>[...] = ...
        m = re.match(r"assign\s+([A-Za-z_]\w*)\s*(?:\[.*?\])?\s*=", clean)
        if m:
            target = m.group(1)
            if target in reg_names:
                violations.append(RTLViolation(
                    line_no=lineno,
                    construct="assign driving reg",
                    line_text=raw_line.strip(),
                    fix=(
                        f"'{target}' is declared as reg — continuous assignment is "
                        "illegal in Verilog-2001.  Remove this assign and drive "
                        f"'{target}' exclusively from an always block using <=."
                    ),
                ))

    return _deduplicate(violations)


def violations_to_feedback(violations: List[RTLViolation]) -> str:
    """
    Format *violations* into a compact repair-prompt section.

    Returns an empty string when *violations* is empty.
    """
    if not violations:
        return ""

    lines = [
        "VERILOG-2001 COMPLIANCE VIOLATIONS — fix ALL before outputting:",
        "",
    ]
    for v in violations:
        lines.append(f"  Line {v.line_no}: [{v.construct}]")
        lines.append(f"    Code: {v.line_text}")
        lines.append(f"    Fix:  {v.fix}")
        lines.append("")
    return "\n".join(lines)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_reg_names(lines: List[str]) -> Set[str]:
    """
    Return the set of signal names declared as ``reg`` in the module.

    Handles patterns such as:
    - ``output reg  [7:0] data_out``
    - ``reg [WIDTH-1:0] counter``
    - ``reg clk_enable``
    - Multi-declaration: ``reg a, b, c;``
    """
    names: Set[str] = set()
    # Pattern: optional output/input qualifier, optional width, then identifiers
    reg_decl = re.compile(
        r"(?:output\s+|input\s+)?reg\b"
        r"(?:\s*(?:signed|unsigned))?"
        r"(?:\s*\[[^\]]*\])?"   # optional [width]
        r"\s*"
        r"([A-Za-z_]\w*)"       # first name
        r"((?:\s*,\s*[A-Za-z_]\w*)*)"  # optional additional names
    )
    for raw in lines:
        clean = re.sub(r"//.*", "", raw)
        for m in reg_decl.finditer(clean):
            names.add(m.group(1))
            # Parse comma-separated additional names
            for extra in re.findall(r"[A-Za-z_]\w*", m.group(2) or ""):
                names.add(extra)
    return names


def _deduplicate(violations: List[RTLViolation]) -> List[RTLViolation]:
    """Sort by line number and remove exact (line_no, construct) duplicates."""
    seen: Set[tuple] = set()
    result: List[RTLViolation] = []
    for v in sorted(violations, key=lambda x: x.line_no):
        key = (v.line_no, v.construct)
        if key not in seen:
            seen.add(key)
            result.append(v)
    return result
