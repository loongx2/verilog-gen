"""
VerilogMaker - AI-powered Verilog code generation using ReAct agents.

A multi-agent framework for automated RTL code generation,
based on the ReAct paradigm (Reasoning + Acting) and inspired by:
- HDLFORGE (two-stage multi-agent with adaptive escalation)
- VerilogCoder (graph-based planning and AST waveform tracing)
- VeriMind (reasoning-first agentic Verilog generation)
- MAKER (massively decomposed agentic processes)
"""

__version__ = "0.1.0"

from verilog_gen.framework import VerilogMaker, GenerationResult, PipelineStage
from verilog_gen.agent.react_engine import (
    BaseReActAgent, Thought, Action, Observation, ActionType, ToolRegistry
)
from verilog_gen.vector_db.knowledge_base import VerilogKnowledgeBase
from verilog_gen.tools.verilog_checker_py import VerilogSyntaxCheckerPy

__all__ = [
    "VerilogMaker",
    "GenerationResult",
    "PipelineStage",
    "BaseReActAgent",
    "Thought",
    "Action",
    "Observation",
    "ActionType",
    "ToolRegistry",
    "VerilogKnowledgeBase",
    "VerilogSyntaxCheckerPy",
]
