"""
VerilogQuickFixer — Deterministic rule-based syntax fixer.

Handles the most common iverilog error patterns without any LLM call.
Run this BEFORE calling the reflexion/debug LLM to avoid wasting API quota
on mechanical text-transformation problems.

Patterns handled:
  1  wire used as l-value   → change internal wire decl to reg
  2  markdown fence leak    → strip ``` markers
  3  for-loop C syntax      → fix i++, i--, 'int' type specifier
  4  input port declared reg → remove 'reg' keyword from port decl
  5  logic keyword (SV)      → replace with reg/wire for Verilog-2001
  6  output wire l-value     → add shadow reg for output wires driven in always
  7  non-constant part-select → rewrite to indexed part-select +: syntax
"""

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)


class VerilogQuickFixer:
    """
    Fast deterministic fixer for common iverilog syntax errors.

    Usage:
        fixer = VerilogQuickFixer()
        fixed, applied = fixer.fix(code, error_message)
        if applied:
            # fixed code is ready for syntax recheck
    """

    def fix(self, code: str, error_msg: str) -> tuple[str, list[str]]:
        """
        Apply all matching deterministic rules.

        Returns:
            (fixed_code, list_of_applied_rule_names)
            If no rules matched, fixed_code == code and list is empty.
        """
        fixed = code
        applied: list[str] = []

        # Rule order matters: strip fences first so subsequent rules
        # operate on clean code.
        fixed, r = self._rule_strip_fences(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_fix_for_loops(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_wire_to_reg(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_input_reg(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_logic_to_reg(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_output_wire_lvalue(fixed, error_msg)
        if r:
            applied.append(r)

        fixed, r = self._rule_nonconstant_partselect(fixed, error_msg)
        if r:
            applied.append(r)

        if applied:
            logger.info(f"QuickFixer applied rules: {applied}")
        return fixed, applied

    # ── Individual rules ──────────────────────────────────────────────────────

    def _rule_strip_fences(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern 5: markdown code-fence leak causes 'macro verilog undefined'
        or syntax error on line 1.
        """
        triggers = (
            ("macro" in error_msg and "undefined" in error_msg)
            or ("syntax error" in error_msg and ":1:" in error_msg)
        )
        if not triggers:
            return code, None

        # Remove opening fences: ```verilog, ```hdl, ``` etc.
        stripped = re.sub(r"^```[a-zA-Z]*\s*\n?", "", code, flags=re.MULTILINE)
        # Remove closing fences
        stripped = re.sub(r"^```\s*$", "", stripped, flags=re.MULTILINE)
        stripped = stripped.strip()

        if stripped != code:
            return stripped, "strip_fences"
        return code, None

    def _rule_fix_for_loops(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern 4: C-style for-loop syntax.
          i++  →  i = i + 1
          i--  →  i = i - 1
          for (int i = ...) → for (i = ...) with integer declared above
        """
        if "Incomprehensible for loop" not in error_msg and not (
            "syntax error" in error_msg and "for" in code
        ):
            return code, None

        patched = code

        # Fix i++ and i-- in loop headers and bodies
        patched = re.sub(r'\b(\w+)\s*\+\+\s*(?=[;)])', r'\1 = \1 + 1', patched)
        patched = re.sub(r'\b(\w+)\s*--\s*(?=[;)])', r'\1 = \1 - 1', patched)

        # Fix for (int i = ...) → for (i = ...) and hoist declaration
        def _hoist_int(m: re.Match) -> str:
            varname = m.group(1)
            rest = m.group(2)
            # We'll hoist the declaration; mark with a comment so we can
            # insert it just before the always block later.
            return f"for ({varname} = {rest}"

        patched = re.sub(
            r'for\s*\(\s*int\s+(\w+)\s*=\s*([^;]+)',
            _hoist_int,
            patched
        )

        # Ensure loop variables used in C-style loops are declared as integer.
        # Find all for-loop variables and add 'integer varname;' before always/initial
        # blocks if not already declared.
        loop_vars = re.findall(r'\bfor\s*\(\s*(\w+)\s*=', patched)
        for var in set(loop_vars):
            already = re.search(
                rf'\b(integer|int|reg|wire|genvar)\b[^;]*\b{re.escape(var)}\b', patched
            )
            if not already:
                # Insert 'integer var;' before the first always/initial that
                # contains this variable.
                patched = re.sub(
                    rf'(always\b[^;{{]*{{[^}}]*\bfor\s*\(\s*{re.escape(var)}\s*=)',
                    rf'integer {var};\n\1',
                    patched,
                    count=1,
                    flags=re.DOTALL
                )

        if patched != code:
            return patched, "fix_for_loops"
        return code, None

    def _rule_wire_to_reg(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern 1: signal 'X' is not a valid l-value — declared here as wire.

        Extracts signal names from all matching error lines and converts their
        internal wire declarations to reg.  Port direction lines (input/output/inout)
        are left untouched; those need a shadow-reg approach which is beyond
        deterministic fixing.
        """
        if "is not a valid l-value" not in error_msg or "declared here as wire" not in error_msg:
            return code, None

        # Extract every signal name that appears before "is not a valid l-value"
        signals = re.findall(r'\b(\w+)\s+is not a valid l-value', error_msg)
        if not signals:
            return code, None

        lines = code.split('\n')
        changed = False

        for sig in set(signals):
            for i, line in enumerate(lines):
                # Skip port direction declarations — they are a different fix
                if re.search(r'\b(input|output|inout)\b', line):
                    continue
                # Match internal wire declaration: optional whitespace, 'wire',
                # optional packed dimension, signal name, then ; or ,
                if re.match(
                    rf'^\s*wire\b.*\b{re.escape(sig)}\s*[;,]', line
                ):
                    lines[i] = line.replace('wire', 'reg', 1)
                    changed = True
                    logger.debug(f"QuickFixer wire→reg: {line.strip()!r}")

        if changed:
            return '\n'.join(lines), "wire_to_reg"
        return code, None

    def _rule_input_reg(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern 6: port cannot be both input and reg.

        Removes 'reg' keyword from port declarations where it is redundant.
        """
        if "reg" not in error_msg and "input" not in error_msg:
            return code, None
        if "port cannot" not in error_msg and "input" not in error_msg:
            return code, None

        # Remove 'reg' that appears directly after input/output in port lists
        patched = re.sub(
            r'\b(input|output)\s+reg\b',
            r'\1',
            code
        )
        if patched != code:
            return patched, "remove_port_reg"
        return code, None

    def _rule_logic_to_reg(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern: 'Net data type requires SystemVerilog'
        Models emit `logic` instead of `reg`/`wire`.
        Replace `logic` with `reg` in signal declarations.
        """
        if "Net data type requires SystemVerilog" not in error_msg and "logic" not in error_msg:
            return code, None
        if "logic" not in code:
            return code, None

        # Replace 'output logic' → 'output reg', 'input logic' → 'input'
        # and standalone 'logic' declarations → 'reg'
        patched = re.sub(r'\boutput\s+logic\b', 'output reg', code)
        patched = re.sub(r'\binput\s+logic\b', 'input', patched)
        patched = re.sub(r'\binout\s+logic\b', 'inout', patched)
        # Standalone declarations: logic [7:0] foo; → reg [7:0] foo;
        patched = re.sub(r'^(\s*)logic\b', r'\1reg', patched, flags=re.MULTILINE)

        if patched != code:
            return patched, "logic_to_reg"
        return code, None

    def _rule_output_wire_lvalue(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern 1 variant: signal is not a valid l-value AND it's an output wire.
        The wire_to_reg rule skips port lines. This rule handles output ports
        that are driven in always blocks by changing `output wire` → `output reg`
        or `output [N:0]` → `output reg [N:0]`.
        """
        if "is not a valid l-value" not in error_msg:
            return code, None

        signals = re.findall(r'\b(\w+)\s+is not a valid l-value', error_msg)
        if not signals:
            return code, None

        lines = code.split('\n')
        changed = False

        for sig in set(signals):
            for i, line in enumerate(lines):
                stripped = line.strip()
                # Match output port declarations containing this signal
                # Patterns: output wire sig, output [N:0] sig, output wire [N:0] sig
                if re.search(rf'\boutput\b', stripped) and re.search(rf'\b{re.escape(sig)}\b', stripped):
                    # output wire [N:0] sig → output reg [N:0] sig
                    if 'wire' in stripped:
                        lines[i] = line.replace('wire', 'reg', 1)
                        changed = True
                    # output [N:0] sig (implicit wire) → output reg [N:0] sig
                    elif 'reg' not in stripped:
                        lines[i] = re.sub(
                            r'\boutput\b',
                            'output reg',
                            line,
                            count=1
                        )
                        changed = True

        if changed:
            return '\n'.join(lines), "output_wire_to_reg"
        return code, None

    def _rule_nonconstant_partselect(self, code: str, error_msg: str) -> tuple[str, Optional[str]]:
        """
        Pattern: 'is not allowed in a constant expression' + 'Part select'
        Rewrites  signal[expr-1:0]  →  signal[0 +: expr]
        and       signal[high:low]  →  signal[low +: (high-low+1)]
        where high or low contains a non-constant variable.
        """
        if "constant expression" not in error_msg and "Part select" not in error_msg:
            return code, None

        # Extract the offending variable names from the error
        offending_vars = re.findall(
            r"A reference to a wire or reg \(`(\w+)'\)", error_msg
        )
        if not offending_vars:
            return code, None

        patched = code
        for var in set(offending_vars):
            # Pattern: sig[expr_with_var - 1 : 0] → sig[0 +: expr_with_var]
            # This is the most common form
            patched = re.sub(
                rf'(\w+)\s*\[\s*([^\[\]]*\b{re.escape(var)}\b[^\[\]]*)\s*-\s*1\s*:\s*0\s*\]',
                lambda m: f"{m.group(1)}[0 +: {m.group(2).strip()}]",
                patched
            )
            # Pattern: sig[expr_with_var : 0] → sig[0 +: expr_with_var + 1]
            patched = re.sub(
                rf'(\w+)\s*\[\s*([^\[\]]*\b{re.escape(var)}\b[^\[\]]*?)\s*:\s*0\s*\]',
                lambda m: f"{m.group(1)}[0 +: ({m.group(2).strip()}) + 1]",
                patched
            )

        if patched != code:
            return patched, "nonconstant_partselect"
        return code, None
