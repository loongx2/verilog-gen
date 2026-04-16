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
