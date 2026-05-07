"""
Unit tests for RTL Verilog-2001 compliance infrastructure.

Tests cover:
  - rtl_validator.py  — static checker for forbidden constructs
  - rtl_knowledge_base.py — SQLite-backed pattern store
"""
from __future__ import annotations

import os
import tempfile

import pytest

from verilog_gen.ip.rtl_validator import (
    RTLViolation,
    validate_verilog2001,
    violations_to_feedback,
    _extract_reg_names,
)
from verilog_gen.ip.rtl_knowledge_base import RTLComplianceDB, _PATTERNS


# ── Helper ────────────────────────────────────────────────────────────────────

def _constructs(violations):
    """Return the set of construct names from a violation list."""
    return {v.construct for v in violations}


# ─────────────────────────────────────────────────────────────────────────────
# TestRTLValidator
# ─────────────────────────────────────────────────────────────────────────────

class TestRTLValidator:
    """validate_verilog2001 detects forbidden SystemVerilog constructs."""

    # ── Clean code ────────────────────────────────────────────────────────────

    def test_clean_verilog2001_no_violations(self):
        code = """\
module counter (
    input  wire       clk,
    input  wire       rst_n,
    output reg  [3:0] count
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) count <= 4'd0;
        else        count <= count + 1'b1;
    end
endmodule"""
        assert validate_verilog2001(code) == []

    # ── SystemVerilog type detection ──────────────────────────────────────────

    def test_detects_logic_type(self):
        code = "module m; logic [3:0] x; endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "logic type" for viol in v)

    def test_detects_byte_type(self):
        code = "module m; byte data; endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "byte type" for viol in v)

    def test_detects_bit_type(self):
        # 'bit' as type declaration (not 1'b0)
        code = "module m; bit flag; endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "bit type" for viol in v)

    def test_bit_literal_not_flagged(self):
        # 1'b0 / 1'b1 should NOT trigger the bit-type pattern
        code = """\
module m;
    reg q;
    always @(posedge clk) q <= 1'b0;
endmodule"""
        assert validate_verilog2001(code) == []

    # ── SystemVerilog always variants ─────────────────────────────────────────

    def test_detects_always_ff(self):
        code = "module m; always_ff @(posedge clk) begin end endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "always_ff" for viol in v)

    def test_detects_always_comb(self):
        code = "module m; always_comb begin end endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "always_comb" for viol in v)

    def test_detects_always_latch(self):
        code = "module m; always_latch begin end endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "always_latch" for viol in v)

    # ── Case variants ─────────────────────────────────────────────────────────

    def test_detects_unique_case(self):
        code = "module m; always @(*) unique case (x) endcase endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "unique case" for viol in v)

    def test_detects_priority_case(self):
        code = "module m; always @(*) priority case (x) endcase endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "priority case" for viol in v)

    # ── Increment/decrement operators ─────────────────────────────────────────

    def test_detects_increment(self):
        code = "module m; initial begin i++; end endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "++ operator" for viol in v)

    def test_detects_decrement(self):
        code = "module m; initial begin i--; end endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "-- operator" for viol in v)

    # ── For-loop with inline type ─────────────────────────────────────────────

    def test_detects_for_integer_inline(self):
        code = "module m; initial for (integer i = 0; i < 8; i++) ; endmodule"
        v = validate_verilog2001(code)
        assert any(viol.construct == "for(type var=...)" for viol in v)

    # ── Structural constructs ─────────────────────────────────────────────────

    def test_detects_interface_keyword(self):
        code = "interface my_if; endinterface"
        v = validate_verilog2001(code)
        assert any(viol.construct == "interface" for viol in v)

    def test_detects_enum(self):
        code = "module m; enum logic [1:0] {A, B} state; endmodule"
        v = validate_verilog2001(code)
        assert "enum" in _constructs(v) or "logic type" in _constructs(v)

    # ── assign → reg cross-check ──────────────────────────────────────────────

    def test_detects_assign_driving_reg(self):
        code = """\
module m (output reg q);
    assign q = 1'b1;
endmodule"""
        v = validate_verilog2001(code)
        assign_viols = [x for x in v if x.construct == "assign driving reg"]
        assert assign_viols, "Expected assign→reg violation"
        assert "q" in assign_viols[0].fix

    def test_assign_wire_not_flagged(self):
        code = """\
module m (output wire q);
    reg q_drv;
    assign q = q_drv ? 1'b0 : 1'bz;
endmodule"""
        v = validate_verilog2001(code)
        assert not any(x.construct == "assign driving reg" for x in v)

    def test_assign_driving_output_reg_scl(self):
        """Reproduces the I2C live test failure: output reg scl_o + assign."""
        code = """\
module i2c (output reg scl_o, output reg sda_o);
    reg scl_oe;
    assign scl_o = scl_oe ? 1'b0 : 1'bz;
    assign sda_o = 1'b0;
endmodule"""
        v = validate_verilog2001(code)
        targets = {x.line_text for x in v if x.construct == "assign driving reg"}
        assert len(targets) == 2  # both scl_o and sda_o

    # ── Line number accuracy ──────────────────────────────────────────────────

    def test_line_numbers_accurate(self):
        code = "module m;\n  logic x;\nendmodule"
        v = validate_verilog2001(code)
        logic_viols = [x for x in v if x.construct == "logic type"]
        assert logic_viols[0].line_no == 2

    # ── Comments are ignored ──────────────────────────────────────────────────

    def test_comment_not_flagged(self):
        code = """\
module m;
    // always_ff would be wrong here
    // logic x;
    reg x;
endmodule"""
        assert validate_verilog2001(code) == []

    # ── violations_to_feedback ────────────────────────────────────────────────

    def test_feedback_empty_when_no_violations(self):
        assert violations_to_feedback([]) == ""

    def test_feedback_contains_construct_and_fix(self):
        v = [RTLViolation(line_no=5, construct="logic type",
                          line_text="logic x;", fix="replace with wire or reg")]
        fb = violations_to_feedback(v)
        assert "logic type" in fb
        assert "replace with wire or reg" in fb
        assert "Line 5" in fb

    # ── Deduplication ─────────────────────────────────────────────────────────

    def test_no_duplicate_violations(self):
        # Two identical patterns on the same line should produce one violation
        code = "module m; logic logic_x; endmodule"
        v = validate_verilog2001(code)
        keys = [(x.line_no, x.construct) for x in v]
        assert len(keys) == len(set(keys))


# ─────────────────────────────────────────────────────────────────────────────
# TestExtractRegNames
# ─────────────────────────────────────────────────────────────────────────────

class TestExtractRegNames:
    """Internal helper for register name extraction."""

    def test_simple_reg(self):
        lines = ["reg [7:0] data;"]
        assert "data" in _extract_reg_names(lines)

    def test_output_reg(self):
        lines = ["output reg q;"]
        assert "q" in _extract_reg_names(lines)

    def test_multi_declaration(self):
        lines = ["reg a, b, c;"]
        names = _extract_reg_names(lines)
        assert {"a", "b", "c"}.issubset(names)

    def test_reg_with_width(self):
        lines = ["reg [15:0] counter;"]
        assert "counter" in _extract_reg_names(lines)

    def test_comment_excluded(self):
        lines = ["// reg fake_reg;"]
        assert "fake_reg" not in _extract_reg_names(lines)


# ─────────────────────────────────────────────────────────────────────────────
# TestRTLComplianceDB
# ─────────────────────────────────────────────────────────────────────────────

class TestRTLComplianceDB:
    """RTLComplianceDB — SQLite-backed knowledge base."""

    @pytest.fixture()
    def db(self, tmp_path):
        """Fresh in-memory DB for each test (uses a temp file)."""
        return RTLComplianceDB(db_path=str(tmp_path / "test.db"))

    # ── Seeding ───────────────────────────────────────────────────────────────

    def test_seeded_on_first_init(self, db):
        assert db.count() == len(_PATTERNS)

    def test_no_duplicate_seed_on_re_init(self, tmp_path):
        path = str(tmp_path / "test.db")
        db1 = RTLComplianceDB(db_path=path)
        count1 = db1.count()
        db2 = RTLComplianceDB(db_path=path)  # second init
        assert db2.count() == count1        # must not double-seed

    # ── Pattern counts ────────────────────────────────────────────────────────

    def test_generic_patterns_exist(self, db):
        assert db.count(ip_type="generic") >= 6

    def test_i2c_patterns_exist(self, db):
        assert db.count(ip_type="i2c") >= 3

    # ── get_rag_context ───────────────────────────────────────────────────────

    def test_context_is_non_empty(self, db):
        ctx = db.get_rag_context("i2c")
        assert len(ctx) > 200

    def test_context_respects_max_chars(self, db):
        ctx = db.get_rag_context("i2c", max_chars=500)
        assert len(ctx) <= 600  # allow slight overrun at boundary

    def test_context_contains_anti_pattern_table(self, db):
        ctx = db.get_rag_context("i2c")
        assert "ANTI-PATTERNS" in ctx or "FORBIDDEN" in ctx

    def test_context_contains_i2c_specific_snippet(self, db):
        ctx = db.get_rag_context("i2c")
        assert "i2c" in ctx.lower() or "scl" in ctx.lower()

    def test_context_cached_between_calls(self, db):
        ctx1 = db.get_rag_context("i2c")
        ctx2 = db.get_rag_context("i2c")
        assert ctx1 is ctx2  # same object (from cache)

    def test_generic_context_has_no_i2c_snippets(self, db):
        ctx = db.get_rag_context("generic")
        # Generic context should not contain I2C-specific i2c_fsm_states snippet
        assert "i2c_fsm_states" not in ctx

    # ── add_pattern ───────────────────────────────────────────────────────────

    def test_add_custom_pattern(self, db):
        initial = db.count()
        db.add_pattern(
            ip_type="uart",
            construct="uart_baud_gen",
            snippet="// UART baud rate generator",
            priority=7,
            notes="Custom test pattern",
        )
        assert db.count() == initial + 1

    def test_custom_pattern_appears_in_context(self, db):
        db.add_pattern(
            ip_type="uart",
            construct="uart_test_snippet",
            snippet="// UART_UNIQUE_TOKEN_XYZ",
            priority=10,
            notes="",
        )
        ctx = db.get_rag_context("uart")
        assert "UART_UNIQUE_TOKEN_XYZ" in ctx

    # ── Context format ────────────────────────────────────────────────────────

    def test_context_starts_with_header(self, db):
        ctx = db.get_rag_context("i2c")
        assert ctx.startswith("VERIFIED VERILOG-2001")

    def test_context_contains_construct_labels(self, db):
        ctx = db.get_rag_context("i2c")
        # Should have at least one [construct] label
        assert "[" in ctx and "]" in ctx
