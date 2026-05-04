"""
Verilog Module Interface Parser.

Extracts module name, parameters, and ports from ANSI-style Verilog-2001
module declarations.  Pure deterministic utility — no LLM involved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Parameter:
    """A module parameter."""
    name: str
    default: str  # raw default-value expression, e.g. "4", "ADDR_WIDTH + 1"


@dataclass
class Port:
    """A single module port."""
    name: str
    direction: str          # "input", "output", "inout"
    width: str = ""         # e.g. "[7:0]", "[DATA_WIDTH-1:0]", "" for 1-bit
    net_type: str = "wire"  # "wire" or "reg"


@dataclass
class ModuleInterface:
    """Parsed interface of a Verilog module."""
    name: str
    parameters: list[Parameter] = field(default_factory=list)
    ports: list[Port] = field(default_factory=list)
    localparams: dict[str, str] = field(default_factory=dict)

    # ── helpers for testbench generation ──

    def port_by_name(self, name: str) -> Port | None:
        for p in self.ports:
            if p.name == name:
                return p
        return None

    def inputs(self) -> list[Port]:
        return [p for p in self.ports if p.direction == "input"]

    def outputs(self) -> list[Port]:
        return [p for p in self.ports if p.direction == "output"]

    def inouts(self) -> list[Port]:
        return [p for p in self.ports if p.direction == "inout"]

    def has_clock(self) -> bool:
        return any(p.name in ("clk", "clock") for p in self.ports if p.direction == "input")

    def has_reset(self) -> bool:
        return any(
            p.name in ("rst_n", "rst", "reset_n", "reset", "rstn")
            for p in self.ports if p.direction == "input"
        )

    def clock_name(self) -> str:
        for p in self.ports:
            if p.direction == "input" and p.name in ("clk", "clock", "clk_write", "clk_read"):
                return p.name
        return "clk"

    def reset_name(self) -> str:
        for p in self.ports:
            if p.direction == "input" and p.name in ("rst_n", "rst", "reset_n", "reset", "rstn"):
                return p.name
        return "rst_n"

    def format_for_prompt(self) -> str:
        """Serialize to a compact text block suitable for LLM prompts."""
        lines: list[str] = [f"Module: {self.name}"]
        if self.parameters:
            lines.append("Parameters:")
            for p in self.parameters:
                lines.append(f"  {p.name} = {p.default}")
        lines.append("Ports:")
        for p in self.ports:
            w = f" {p.width}" if p.width else ""
            lines.append(f"  {p.direction} {p.net_type}{w} {p.name}")
        if self.localparams:
            lines.append("Localparams (COPY VERBATIM into testbench — do NOT recompute from CLK_FREQ/BAUD_RATE):")
            for name, value in self.localparams.items():
                lines.append(f"  localparam {name} = {value};")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def parse_module(code: str) -> ModuleInterface:
    """Parse a Verilog-2001 ANSI-style module declaration.

    Supports:
      - ``module name #(parameter ...) (port_list);``
      - ``module name (port_list);``
      - Parameterized widths like ``[DATA_WIDTH-1:0]``
      - ``input wire``, ``output reg``, ``inout wire``
      - Aligned / extra-whitespace port lists
    """
    # Strip single-line comments to simplify parsing
    stripped = re.sub(r"//[^\n]*", "", code)
    # Strip block comments
    stripped = re.sub(r"/\*.*?\*/", "", stripped, flags=re.DOTALL)

    # ── Extract module name ──
    mod_match = re.search(r"\bmodule\s+(\w+)", stripped)
    if not mod_match:
        raise ValueError("No 'module <name>' found in code")
    mod_name = mod_match.group(1)

    # ── Extract parameter block (if any) ──
    parameters = _parse_parameters(stripped, mod_match.end())

    # ── Extract port list ──
    ports = _parse_ports(stripped, mod_match.end())

    # ── Extract localparams ──
    localparams = extract_localparams(code)

    return ModuleInterface(name=mod_name, parameters=parameters, ports=ports, localparams=localparams)


def extract_localparams(code: str) -> dict[str, str]:
    """Extract all localparam declarations from Verilog source code.

    Handles both:
      ``localparam NAME = VALUE;``
      ``localparam [type] NAME = VALUE;``

    Returns a dict mapping parameter name to its raw value expression.
    Values have leading/trailing whitespace stripped.
    """
    # Strip comments first
    stripped = re.sub(r"//[^\n]*", "", code)
    stripped = re.sub(r"/\*.*?\*/", "", stripped, flags=re.DOTALL)

    result: dict[str, str] = {}
    # Pattern: localparam [optional type/width] NAME = VALUE ;
    pattern = re.compile(
        r"\blocalparam\b"
        r"(?:\s+(?:integer|real|time|reg|wire|signed|unsigned|\[[^\]]*\]))*"
        r"\s+(\w+)"         # name
        r"\s*=\s*"
        r"([^;]+);",         # value (everything up to semicolon)
        re.MULTILINE,
    )
    for m in pattern.finditer(stripped):
        name = m.group(1).strip()
        value = m.group(2).strip()
        result[name] = value
    return result


def _parse_parameters(code: str, search_start: int) -> list[Parameter]:
    """Extract parameters from ``#( ... )`` block after module name."""
    # Look for #( ... ) between module name and port list
    rest = code[search_start:]
    param_block_match = re.search(r"#\s*\((.*?)\)\s*\(", rest, re.DOTALL)
    if not param_block_match:
        return []

    block = param_block_match.group(1)
    params: list[Parameter] = []

    # Split on commas that are not inside nested parentheses
    parts = _split_top_level(block, ",")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Match: [optional whitespace] parameter [optional signed] [optional range] NAME = DEFAULT
        m = re.match(
            r"(?:parameter\s+)?(?:signed\s+)?(?:\[[^\]]*\]\s*)?(\w+)\s*=\s*(.+)",
            part,
            re.DOTALL,
        )
        if m:
            params.append(Parameter(name=m.group(1).strip(), default=m.group(2).strip()))
    return params


def _parse_ports(code: str, search_start: int) -> list[Port]:
    """Extract ports from the ``( ... )`` port list."""
    rest = code[search_start:]

    # Skip past an optional #(...) parameter block
    param_match = re.search(r"#\s*\(", rest)
    if param_match:
        # Find the matching closing paren
        depth = 0
        idx = param_match.start()
        for i in range(idx, len(rest)):
            if rest[i] == "(":
                depth += 1
            elif rest[i] == ")":
                depth -= 1
                if depth == 0:
                    rest = rest[i + 1:]
                    break

    # Now find the port list parentheses
    port_start = rest.find("(")
    if port_start == -1:
        return []

    # Find matching closing paren
    depth = 0
    port_end = -1
    for i in range(port_start, len(rest)):
        if rest[i] == "(":
            depth += 1
        elif rest[i] == ")":
            depth -= 1
            if depth == 0:
                port_end = i
                break
    if port_end == -1:
        return []

    port_block = rest[port_start + 1: port_end]

    ports: list[Port] = []
    parts = _split_top_level(port_block, ",")
    for part in parts:
        port = _parse_single_port(part.strip())
        if port:
            ports.append(port)
    return ports


# Pattern for a single ANSI port declaration:
#   [direction] [net_type] [signed] [width] name
_PORT_RE = re.compile(
    r"(?P<dir>input|output|inout)"
    r"(?:\s+(?P<net>wire|reg))?"
    r"(?:\s+signed)?"
    r"(?:\s+(?P<width>\[[^\]]+\]))?"
    r"\s+(?P<name>\w+)"
)


def _parse_single_port(text: str) -> Port | None:
    """Parse a single port declaration like ``input wire [7:0] data``."""
    text = " ".join(text.split())  # normalize whitespace
    if not text:
        return None
    m = _PORT_RE.match(text)
    if not m:
        return None
    direction = m.group("dir")
    net_type = m.group("net") or ("reg" if direction == "output" else "wire")
    width = m.group("width") or ""
    name = m.group("name")
    return Port(name=name, direction=direction, width=width, net_type=net_type)


def _split_top_level(text: str, delimiter: str) -> list[str]:
    """Split *text* on *delimiter* but only at top-level (not inside brackets)."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == delimiter and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return parts
