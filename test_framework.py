#!/usr/bin/env python
"""
Test script to verify the VerilogMaker framework.

Run with: source venv/bin/activate && python test_framework.py
"""

import sys
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")

def test_imports():
    """Test all imports."""
    print("=" * 60)
    print("TEST 1: Imports")
    print("=" * 60)
    
    from verilog_maker import (
        VerilogMaker, GenerationResult, PipelineStage,
        BaseReActAgent, Thought, Action, Observation,
        ActionType, ToolRegistry, VerilogKnowledgeBase
    )
    print("  All imports OK")
    return True

def test_knowledge_base():
    """Test knowledge base."""
    print("\n" + "=" * 60)
    print("TEST 2: Knowledge Base")
    print("=" * 60)
    
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    
    kb = VerilogKnowledgeBase()
    kb.load_default_knowledge()
    
    print(f"  Documents loaded: {kb.size}")
    
    # Test search
    results = kb.search("Create a FIFO buffer with depth 16", k=3)
    print(f"  Search results: {len(results)}")
    for r in results[:2]:
        print(f"    - [{r['category']}] score={r['score']:.3f}")
    
    # Test category search
    results = kb.search_by_category(
        "FSM state machine",
        ["code_snippet", "pattern"],
        k_per_category=2
    )
    print(f"  Category search results: {len(results)}")
    
    print("  Knowledge base OK")
    return True

def test_tools():
    """Test tools."""
    print("\n" + "=" * 60)
    print("TEST 3: Tools")
    print("=" * 60)
    
    from verilog_maker.tools.verilog_tools import (
        VerilogSyntaxChecker, VerilogSimulator,
        ASTWaveformTracer, VerilogKnowledgeRetriever
    )
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    from verilog_maker.agent.react_engine import ToolRegistry, Observation
    
    # Syntax checker
    checker = VerilogSyntaxChecker()
    print(f"  Syntax checker available: {checker.available}")
    
    test_code = """module test #(parameter WIDTH = 8)(
    input wire clk,
    input wire rst_n,
    input wire [WIDTH-1:0] data_in,
    output reg [WIDTH-1:0] data_out
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            data_out <= {WIDTH{1'b0}};
        end else begin
            data_out <= data_in;
        end
    end
endmodule"""
    
    result = checker.execute(test_code)
    print(f"  Syntax check: {'PASS' if result.success else 'FAIL'}")
    print(f"  Message: {result.content[:80]}")
    
    # AST tracer
    tracer = ASTWaveformTracer()
    result = tracer.execute(test_code, "data_out", 100)
    print(f"  AST tracer: {'PASS' if result.success else 'FAIL'}")
    print(f"  Dependencies: {result.metadata.get('dependencies', [])}")
    
    # Knowledge retriever
    kb = VerilogKnowledgeBase()
    kb.load_default_knowledge()
    retriever = VerilogKnowledgeRetriever(kb)
    result = retriever.execute("counter module", k=3)
    print(f"  Knowledge retriever: {'PASS' if result.success else 'FAIL'}")
    print(f"  Results: {result.metadata.get('results_count', 0)}")
    
    # Tool registry
    registry = ToolRegistry()
    registry.register("check_syntax", checker)
    registry.register("retrieve_knowledge", retriever)
    print(f"  Tool registry tools: {registry.list_tools()}")
    
    print("  Tools OK")
    return True

def test_agents():
    """Test agent classes (without LLM calls)."""
    print("\n" + "=" * 60)
    print("TEST 4: Agent Classes")
    print("=" * 60)
    
    from verilog_maker.agent.react_engine import (
        Thought, Action, Observation, ActionType, ToolRegistry
    )
    from verilog_maker.agent.multi_agent import (
        PlannerAgent, CoderAgent, JudgeAgent,
        ReflexionAgent, DebugAgent
    )
    
    # Test Thought/Action/Observation creation
    thought = Thought("Testing", "next_step", 0.9)
    print(f"  Thought: {thought}")
    
    action = Action(ActionType.GENERATE_CODE, {"code": "test"}, "coder")
    print(f"  Action: {action}")
    
    obs = Observation(True, "Test result", {"key": "value"})
    print(f"  Observation: {obs}")
    
    print("  Agent classes OK")
    return True

def test_framework_initialization():
    """Test framework initialization (without LLM calls)."""
    print("\n" + "=" * 60)
    print("TEST 5: Framework Initialization")
    print("=" * 60)
    
    from verilog_maker.framework import VerilogMaker
    
    print("  Initializing VerilogMaker (this loads the knowledge base)...")
    try:
        vm = VerilogMaker(
            ollama_base_url="http://localhost:11434",
            model="gemma4:e4b",
            output_dir="output"
        )
        print("  Framework initialized OK")
        print(f"  Knowledge base size: {vm.knowledge_base.size}")
        print(f"  Available tools: {vm.tool_registry.list_tools()}")
        
        # Check Ollama connection
        if vm.check_ollama_connection():
            print("  Ollama connection: OK")
        else:
            print("  Ollama connection: NOT AVAILABLE (run 'ollama serve')")
        
        return True
    except Exception as e:
        print(f"  Framework init failed: {e}")
        return False

def main():
    """Run all tests."""
    tests = [
        test_imports,
        test_knowledge_base,
        test_tools,
        test_agents,
        test_framework_initialization,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            if test():
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
    
    print("\n" + "=" * 60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("=" * 60)
    
    return failed == 0

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
