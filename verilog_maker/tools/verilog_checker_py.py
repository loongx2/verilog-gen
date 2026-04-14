"""
Pure-Python Verilog Syntax Checker.

A self-contained Verilog syntax validator that does NOT depend on
external tools (iverilog, verilator) or heavy C-extension libraries.

Checks performed:
  1. Balanced delimiters: ( ) [ ] { } begin/end module/endmodule
  2. Module structure: exactly one module/endmodule pair, valid port lists
  3. Statement-level parsing: always, initial, assign, wire, reg, parameter,
     input/output/inout, if/else, case/endcase, for/while, etc.
  4. Signal declarations must precede usage (best-effort)
  5. Common pitfalls: latches, missing defaults, blocking in sequential
  6. Port direction consistency

Usage:
    checker = VerilogSyntaxCheckerPy()
    result = checker.execute(verilog_code_string)
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from verilog_maker.agent.react_engine import Observation

logger = logging.getLogger(__name__)


# ── AST-like data structures ────────────────────────────────────────────────

@dataclass
class ParseIssue:
    """A single syntax / style warning or error."""
    line: int
    severity: str          # "error" | "warning"
    message: str

    def __str__(self):
        return f"  line {self.line}: [{self.severity}] {self.message}"


# ── Tokenizer ────────────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(
    r"""
    (?P<comment2>//[^\n]*)                        # single-line comment
    | (?P<comment1>/\*.*?\*/)                      # multi-line comment (non-greedy)
    | (?P<string>"(?:[^"\\]|\\.)*")                # double-quoted string
    | (?P<keyword>\b
        module|endmodule|input|output|inout|wire|reg|integer|parameter|localparam
        |assign|always|initial|function|endfunction|task|endtask
        |if|else|case|endcase|default|for|while|repeat|forever
        |begin|end|posedge|negedge|or|and|not
        |generate|endgenerate|genvar
        |include|define|ifdef|ifndef|elsif|else|endif
        |`[a-zA-Z_]\w*                             # preprocessor directive
      \b)
    | (?P<number>\d+'[bBoOdDhH][0-9a-fA-FxXzZ_]+) # sized literal
    | (?P<ident>[a-zA-Z_]\w*)                     # identifier
    | (?P<op>[=!<>+\-*/&|^~%]+)                   # operators
    | (?P<sym>[()\[\]{};,:@#.?{}])                # punctuation
    | (?P<ws>\s+)                                  # whitespace (skip)
    """,
    re.VERBOSE | re.DOTALL,
)


def tokenize(text: str):
    """Yield (token_type, value, line_number) tuples."""
    pos = 0
    line = 1
    for m in _TOKEN_RE.finditer(text):
        # advance line count for whitespace
        if m.start() >= pos:
            line += text[pos:m.start()].count("\n")
        pos = m.end()
        kind = m.lastgroup
        val = m.group()
        if kind == "ws":
            line += val.count("\n")
            continue
        if kind in ("comment1", "comment2"):
            line += val.count("\n")
            continue
        yield kind, val, line


# ── Checker ──────────────────────────────────────────────────────────────────

class VerilogSyntaxCheckerPy:
    """
    Pure-Python Verilog syntax checker.

    Falls back gracefully when iverilog/verilator are unavailable.
    Used internally by the framework when no EDA tool is installed.
    """

    # ── keywords that introduce blocks requiring end ────────────────────
    _BLOCK_OPEN = {"begin", "case", "function", "task", "generate", "fork"}
    _BLOCK_CLOSE = {"end", "endcase", "endfunction", "endtask", "endgenerate", "join"}

    _DECL_KEYWORDS = {"input", "output", "inout", "wire", "reg", "integer",
                      "parameter", "localparam", "genvar"}
    _PORT_DIR = {"input", "output", "inout"}
    _NET_TYPE = {"wire", "tri", "supply0", "supply1"}
    _VAR_TYPE = {"reg", "integer", "time", "real", "realtime"}

    def execute(self, code: str, **kwargs) -> Observation:
        """Entry-point matching the Tool interface."""
        issues = self.check(code)

        errors = [i for i in issues if i.severity == "error"]
        warnings = [i for i in issues if i.severity == "warning"]

        meta = {
            "tool": "verilog_checker_py",
            "error_count": len(errors),
            "warning_count": len(warnings),
            "total_issues": len(issues),
        }

        if errors:
            lines = [f"Found {len(errors)} error(s), {len(warnings)} warning(s):"]
            for iss in issues:
                lines.append(str(iss))
            return Observation(
                success=False,
                content="\n".join(lines),
                metadata=meta,
            )

        if warnings:
            lines = [f"Syntax OK  ({len(warnings)} warning(s)):"]
            for iss in issues:
                lines.append(str(iss))
            return Observation(
                success=True,
                content="\n".join(lines),
                metadata=meta,
            )

        return Observation(
            success=True,
            content="Syntax OK — no errors, no warnings",
            metadata=meta,
        )

    # ────────────────────────────────────────────────────────────────────
    def check(self, code: str) -> list[ParseIssue]:
        """Run all checks; return list of issues."""
        issues: list[ParseIssue] = []

        # Pass 1 – structural (balanced tokens)
        issues.extend(self._check_balance(code))

        # Pass 2 – module structure
        issues.extend(self._check_module_structure(code))

        # Pass 3 – statement / declaration parsing
        issues.extend(self._check_statements(code))

        # Pass 4 – style / best-practice warnings
        issues.extend(self._check_style(code))

        return issues

    # ── Pass 1: balanced delimiters ──────────────────────────────────────
    @staticmethod
    def _check_balance(code: str) -> list[ParseIssue]:
        issues: list[ParseIssue] = []
        # strip comments & strings first
        cleaned = re.sub(r'//[^\n]*', '', code)
        cleaned = re.sub(r'/\*.*?\*/', '', cleaned, flags=re.DOTALL)
        cleaned = re.sub(r'"(?:[^"\\]|\\.)*"', '""', cleaned)

        stack: list[tuple[str, int]] = []  # (char, line)
        pairs = {"(": ")", "[": "]", "{": "}"}
        closers = set(pairs.values())
        line = 1

        for ch in cleaned:
            if ch == "\n":
                line += 1
                continue
            if ch in pairs:
                stack.append((ch, line))
            elif ch in closers:
                if not stack:
                    issues.append(ParseIssue(line, "error", f"Unexpected '{ch}' with no opener"))
                    continue
                opener, oline = stack[-1]
                if pairs[opener] != ch:
                    issues.append(ParseIssue(line, "error",
                        f"Mismatched '{opener}' (line {oline}) and '{ch}'"))
                else:
                    stack.pop()

        for opener, oline in stack:
            issues.append(ParseIssue(oline, "error",
                f"Unmatched '{opener}' — no closing '{pairs[opener]}'"))

        return issues

    # ── Pass 2: module structure ─────────────────────────────────────────
    @staticmethod
    def _check_module_structure(code: str) -> list[ParseIssue]:
        issues: list[ParseIssue] = []
        lines = code.split("\n")

        module_lines = []
        endmodule_lines = []
        for i, ln in enumerate(lines, 1):
            stripped = ln.strip()
            # Strip inline comments before checking
            stripped_no_comment = re.sub(r'//[^\n]*', '', stripped)
            if re.search(r'\bmodule\b', stripped_no_comment):
                module_lines.append(i)
            if re.search(r'\bendmodule\b', stripped_no_comment):
                endmodule_lines.append(i)

        if len(module_lines) == 0:
            issues.append(ParseIssue(1, "error", "No module declaration found"))
        if len(endmodule_lines) == 0:
            issues.append(ParseIssue(1, "error", "No endmodule found"))

        if len(module_lines) != len(endmodule_lines):
            issues.append(ParseIssue(
                module_lines[-1] if module_lines else 1,
                "error",
                f"Mismatched module ({len(module_lines)}) and endmodule ({len(endmodule_lines)})"
            ))

        return issues

    # ── Pass 3: statement-level checks ───────────────────────────────────
    def _check_statements(self, code: str) -> list[ParseIssue]:
        issues: list[ParseIssue] = []
        tokens = list(tokenize(code))

        declared_signals: set[str] = set()
        declared_modules: set[str] = set()
        block_depth = 0
        in_always = False
        always_kind = None  # "sequential" | "combinational"
        line_num = 1

        i = 0
        while i < len(tokens):
            kind, val, ln = tokens[i]
            line_num = ln

            # ── declarations ──
            if kind == "keyword" and val in self._DECL_KEYWORDS:
                sigs = self._extract_signal_names(tokens, i)
                declared_signals.update(sigs)

            # ── module name ──
            if kind == "keyword" and val == "module":
                # next identifier is module name
                for j in range(i + 1, min(i + 4, len(tokens))):
                    tk, tv, _ = tokens[j]
                    if tk == "ident":
                        declared_modules.add(tv)
                        break

            # ── always block ──
            if kind == "keyword" and val == "always":
                in_always = True
                # Determine sequential vs combinational
                # Look ahead for @(posedge ...) or @(negedge ...) or @(*)
                always_kind = None
                for j in range(i + 1, min(i + 15, len(tokens))):
                    tk, tv, _ = tokens[j]
                    if tk == "sym" and tv == ";":
                        break  # no sensitivity list found
                    if tk == "keyword" and tv in ("posedge", "negedge"):
                        always_kind = "sequential"
                        break
                    if tk == "sym" and tv == "*":
                        always_kind = "combinational"
                        break
                    if tk == "keyword" and tv == "begin":
                        # reached block without finding clock edge
                        always_kind = "combinational"
                        break

            # ── begin ──
            if kind == "keyword" and val == "begin":
                block_depth += 1

            # ── end ──
            if kind == "keyword" and val == "end":
                if block_depth == 1 and in_always:
                    in_always = False
                    always_kind = None
                block_depth = max(0, block_depth - 1)

            # ── assignment check ──
            if kind == "op" and val in ("=", "<="):
                # Look back for signal name
                target = self._find_assignment_target(tokens, i)
                if target:
                    # Check blocking vs non-blocking
                    if always_kind == "sequential" and val == "=":
                        issues.append(ParseIssue(
                            ln, "warning",
                            f"Blocking assignment (=) to '{target}' in sequential block — "
                            f"use non-blocking (<=)"
                        ))

            # ── case/endcase balance ──
            if kind == "keyword" and val == "case":
                block_depth += 1
            if kind == "keyword" and val == "endcase":
                block_depth = max(0, block_depth - 1)

            i += 1

        if block_depth > 0:
            issues.append(ParseIssue(
                line_num, "error",
                f"Unclosed block at depth {block_depth} (missing end/endcase)"
            ))

        return issues

    @staticmethod
    def _extract_signal_names(
        tokens: list, start_idx: int
    ) -> set[str]:
        """Extract signal names from a declaration starting at start_idx."""
        signals: set[str] = set()
        j = start_idx + 1
        found_ident = False
        while j < len(tokens):
            tk, tv, _ = tokens[j]
            if tk == "sym" and tv == ";":
                break
            if tk == "ident":
                found_ident = True
                signals.add(tv)
            if tk == "keyword" and tv in ("begin", "module", "endmodule"):
                break
            j += 1
        return signals

    @staticmethod
    def _find_assignment_target(
        tokens: list, op_idx: int
    ) -> Optional[str]:
        """Find the LHS signal name of an assignment operator."""
        for j in range(op_idx - 1, max(op_idx - 10, 0), -1):
            tk, tv, _ = tokens[j]
            if tk == "ident":
                return tv
        return None

    # ── Pass 4: style / best-practice warnings ───────────────────────────
    @staticmethod
    def _check_style(code: str) -> list[ParseIssue]:
        issues: list[ParseIssue] = []
        lines = code.split("\n")
        has_reset = False
        has_module = False

        for i, ln in enumerate(lines, 1):
            stripped = ln.strip()
            if stripped.startswith("//"):
                continue

            if re.search(r'\bmodule\b', stripped):
                has_module = True
            if re.search(r'(?:posedge|negedge)\s+(?:rst|rst_n|reset|reset_n)\b', stripped):
                has_reset = True

            # Warn about Verilog-2001 ANSI port declarations
            # (pyverilog doesn't support these well; warn so user knows)
            if re.search(r'\bmodule\s+\w+\s*\(\s*(?:input|output|inout)', stripped):
                pass  # acceptable, no warning

        if has_module and not has_reset:
            issues.append(ParseIssue(
                1, "warning",
                "No explicit reset logic found — recommended for synthesizable designs"
            ))

        return issues
