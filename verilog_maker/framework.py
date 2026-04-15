"""
VerilogMaker Framework - Main Orchestrator.

Implements a two-stage multi-agent framework for Verilog code generation:
- Stage A (Primary): Local LLM (gemma4:e4b) with iterative generation and repair
- Stage B (Escalation): Notified when Stage A stalls (requires larger model)

Based on HDLFORGE, VerilogCoder, VeriMind, and MAKER papers.
"""

import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

# Suppress transformers/accelerate stderr noise before they are imported
os.environ["TRANSFORMERS_VERBOSITY"] = "error"
os.environ["ACCELERATE_LOG_LEVEL"] = "warning"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

# Suppress noisy library INFO logs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)
logging.getLogger("transformers.modeling_utils").setLevel(logging.ERROR)
logging.getLogger("accelerate").setLevel(logging.WARNING)
logging.getLogger("faiss").setLevel(logging.WARNING)

from verilog_maker.agent.react_engine import ToolRegistry, Observation
from verilog_maker.agent.ollama_client import OllamaClient
from verilog_maker.agent.multi_agent import (
    PlannerAgent, CoderAgent, JudgeAgent, ReflexionAgent, DebugAgent
)
from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
from verilog_maker.tools.verilog_tools import (
    VerilogSyntaxChecker, VerilogSimulator, ASTWaveformTracer, VerilogKnowledgeRetriever
)
from verilog_maker.prompts.templates import ORCHESTRATOR_PROMPT

logger = logging.getLogger(__name__)


class PipelineStage(Enum):
    """Stages in the Verilog generation pipeline."""
    INIT = "init"
    RETRIEVE_KNOWLEDGE = "retrieve_knowledge"
    PLAN = "plan"
    CODE = "code"
    JUDGE = "judge"
    REFLEXION = "reflexion"
    DEBUG = "debug"
    COMPLETE = "complete"
    ESCALATION = "escalation"
    FAILED = "failed"


@dataclass
class GenerationResult:
    """Result from a Verilog generation attempt."""
    specification: str
    verilog_code: str = ""
    testbench_code: str = ""
    pipeline_stage: PipelineStage = PipelineStage.INIT
    success: bool = False
    plans: list[str] = field(default_factory=list)
    selected_plan: str = ""
    iterations: int = 0
    max_iterations: int = 5
    diagnostics: dict = field(default_factory=dict)
    error_messages: list[str] = field(default_factory=list)
    retrieved_knowledge: list[dict] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    output_file: str = ""

    def to_dict(self) -> dict:
        return {
            "specification": self.specification,
            "success": self.success,
            "pipeline_stage": self.pipeline_stage.value,
            "iterations": self.iterations,
            "retrieved_knowledge_count": len(self.retrieved_knowledge),
            "plans_generated": len(self.plans),
            "error_count": len(self.error_messages),
            "timestamp": self.timestamp,
            "output_file": self.output_file
        }


class VerilogMaker:
    """
    Main orchestrator for Verilog code generation.
    
    Implements a two-stage multi-agent pipeline:
    
    STAGE A (Primary Solver):
    - Uses local LLM (gemma4:e4b via Ollama)
    - Iteratively generates, tests, and repairs code
    - Tools: syntax checker, simulator, knowledge retriever
    - Micro-agents: Planner, Coder, Judge, Reflexion, Debug
    
    STAGE B (Escalation - Informed Power Mode):
    - Triggered when Stage A stalls
    - Would use a larger model (not implemented for local-only)
    - Receives full context from Stage A attempts
    
    The framework follows the ReAct paradigm (Thought-Action-Observation)
    and the MAKER paper's microagent decomposition approach.
    
    Usage:
        vm = VerilogMaker()
        result = vm.generate("Create a 16-depth FIFO with 8-bit data")
        print(result.verilog_code)
    """
    
    def __init__(
        self,
        ollama_base_url: str = "http://localhost:11434",
        model: str = "gemma4:e4b",
        output_dir: str = "output",
        persist_kb: bool = True,
        kb_dir: str = "knowledge_base",
        max_plans: int = 3,
        max_code_attempts: int = 5,
        max_debug_iterations: int = 5,
        temperature: float = 0.7
    ):
        # Configuration
        self.model = model
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.kb_dir = Path(kb_dir) if persist_kb else None
        
        # Pipeline parameters
        self.max_plans = max_plans
        self.max_code_attempts = max_code_attempts
        self.max_debug_iterations = max_debug_iterations
        
        # Initialize LLM client
        self.llm_client = OllamaClient(
            base_url=ollama_base_url,
            default_model=model,
            temperature=temperature
        )
        
        # Initialize knowledge base
        kb_persist_dir = str(self.kb_dir) if self.kb_dir else None
        self.knowledge_base = VerilogKnowledgeBase(persist_dir=kb_persist_dir)
        self.knowledge_base.load_default_knowledge()
        
        # Initialize tools
        self.tool_registry = self._setup_tools()
        
        # Initialize agents
        self.planner = PlannerAgent(
            llm_client=self.llm_client,
            tool_registry=self.tool_registry,
            model=model,
            max_steps=8
        )
        self.coder = CoderAgent(
            llm_client=self.llm_client,
            tool_registry=self.tool_registry,
            model=model,
            max_steps=10
        )
        self.judge = JudgeAgent(
            llm_client=self.llm_client,
            tool_registry=self.tool_registry,
            model=model,
            max_steps=5
        )
        self.reflexion = ReflexionAgent(
            llm_client=self.llm_client,
            tool_registry=self.tool_registry,
            model=model,
            max_steps=8
        )
        self.debug = DebugAgent(
            llm_client=self.llm_client,
            tool_registry=self.tool_registry,
            model=model,
            max_steps=10
        )
        
        logger.info(f"VerilogMaker initialized with model={model}")

    def _setup_tools(self) -> ToolRegistry:
        """Initialize and register all tools."""
        registry = ToolRegistry()
        
        # Syntax checker
        syntax_checker = VerilogSyntaxChecker(tool="iverilog")
        registry.register("check_syntax", syntax_checker)
        
        # Simulator
        simulator = VerilogSimulator()
        registry.register("simulate", simulator)
        
        # AST waveform tracer
        tracer = ASTWaveformTracer()
        registry.register("debug", tracer)
        
        # Knowledge retriever
        retriever = VerilogKnowledgeRetriever(self.knowledge_base)
        registry.register("retrieve_knowledge", retriever)
        
        logger.info(f"Tools registered: {registry.list_tools()}")
        return registry

    def generate(self, specification: str) -> GenerationResult:
        """
        Generate Verilog code from a specification.
        
        Pipeline:
        1. Retrieve relevant knowledge from vector DB
        2. Generate implementation plans (Planner)
        3. Synthesize code from best plan (Coder)
        4. Validate code (Judge)
        5. Fix issues (Reflexion)
        6. Debug functional failures (Debug)
        
        Args:
            specification: Natural language description of the module
            
        Returns:
            GenerationResult with code and metadata
        """
        logger.info(f"Starting generation for: {specification[:100]}...")
        
        result = GenerationResult(specification=specification)
        start_time = time.time()
        
        try:
            # Stage 1: Knowledge Retrieval
            result = self._stage_retrieve_knowledge(result)
            
            # Stage 2: Planning
            result = self._stage_plan(result)
            if not result.plans:
                result.pipeline_stage = PipelineStage.FAILED
                result.error_messages.append("No valid plans generated")
                return result
            
            # Stage 3: Code Generation
            result = self._stage_code(result)
            if not result.verilog_code:
                result.pipeline_stage = PipelineStage.FAILED
                result.error_messages.append("Code generation failed")
                return result
            
            # Stage 4: Judging & Validation
            result = self._stage_judge(result)
            
            # Stage 5: Reflexion (if needed)
            if not result.diagnostics.get("syntax_pass", False):
                result = self._stage_reflexion(result)
            
            # Stage 6: Debug (if we have testbench)
            if result.testbench_code and not result.success:
                result = self._stage_debug(result)
            
            # Finalize
            result.pipeline_stage = PipelineStage.COMPLETE
            result.success = result.diagnostics.get("syntax_pass", False)
            result.output_file = self._save_result(result)
            
            elapsed = time.time() - start_time
            logger.info(
                f"Generation complete in {elapsed:.1f}s: "
                f"success={result.success}, file={result.output_file}"
            )
            
        except Exception as e:
            logger.error(f"Generation failed with exception: {e}", exc_info=True)
            result.pipeline_stage = PipelineStage.FAILED
            result.error_messages.append(str(e))
        
        return result

    def _stage_retrieve_knowledge(self, result: GenerationResult) -> GenerationResult:
        """Stage 1: Retrieve relevant knowledge from vector DB."""
        result.pipeline_stage = PipelineStage.RETRIEVE_KNOWLEDGE
        logger.info("Stage 1: Retrieving knowledge...")
        
        # Search for relevant knowledge
        knowledge = self.knowledge_base.search_by_category(
            query=result.specification,
            categories=["code_snippet", "pattern", "signal", "verification"],
            k_per_category=3
        )
        
        result.retrieved_knowledge = knowledge
        logger.info(f"Retrieved {len(knowledge)} knowledge entries")
        
        return result

    def _stage_plan(self, result: GenerationResult) -> GenerationResult:
        """Stage 2: Generate implementation plans."""
        result.pipeline_stage = PipelineStage.PLAN
        logger.info("Stage 2: Generating plans...")
        
        # Build enriched context with retrieved knowledge
        knowledge_text = "\n\n".join(
            f"[{k['category']}] {k['text']}"
            for k in result.retrieved_knowledge[:5]
        )
        
        # Generate multiple plans
        plans = []
        for i in range(self.max_plans):
            plan_task = f"""
            Generate implementation plan #{i+1} for:
            
            SPECIFICATION:
            {result.specification}
            
            RELEVANT KNOWLEDGE:
            {knowledge_text}
            
            Provide a unique approach considering different:
            - Architecture styles (FSM, pipeline, datapath)
            - Resource utilization strategies
            - Interface designs
            """
            
            self.planner.context = knowledge_text
            history = self.planner.run(plan_task)
            plan_output = self.planner.get_final_output()
            
            if plan_output:
                plans.append(plan_output)
                logger.info(f"Generated plan #{i+1}")
        
        result.plans = plans
        result.selected_plan = plans[0] if plans else ""
        result.iterations += 1
        
        logger.info(f"Generated {len(plans)} plans")
        return result

    def _stage_code(self, result: GenerationResult) -> GenerationResult:
        """Stage 3: Synthesize Verilog code from the selected plan.

        The LLM generates code, and if syntax errors are found, the LLM
        Reflexion agent proposes AND applies fixes automatically.
        No human intervention — the LLM closes the error-fix-verify loop.
        """
        result.pipeline_stage = PipelineStage.CODE
        logger.info("Stage 3: Generating code...")

        # Build knowledge context
        knowledge_text = "\n\n".join(
            f"[{k['category']}] {k['text']}"
            for k in result.retrieved_knowledge[:5]
        )

        for attempt in range(self.max_code_attempts):
            logger.info(f"Code attempt {attempt + 1}/{self.max_code_attempts}")

            # Generate code
            code = self.coder.generate_code(
                specification=result.specification,
                plan=result.selected_plan,
                retrieved_knowledge=knowledge_text
            )

            if code:
                result.verilog_code = code

                # Quick syntax check
                syntax_obs = self.tool_registry.execute(
                    "check_syntax", code=code
                )

                if syntax_obs.success:
                    logger.info(f"Code generation succeeded on attempt {attempt + 1}")
                    result.diagnostics["syntax_pass"] = True
                    return result
                else:
                    logger.warning(f"Syntax check failed: {syntax_obs.content[:200]}")
                    result.diagnostics["syntax_pass"] = False
                    result.error_messages.append(
                        f"Attempt {attempt+1}: {syntax_obs.content[:200]}"
                    )

                    # LLM Reflexion: propose AND apply fix automatically
                    logger.info(f"LLM Reflexion fixing attempt {attempt + 1}...")
                    fixed_code = self.reflexion.propose_fix(
                        original_code=code,
                        error_info=syntax_obs.content
                    )

                    # The LLM returns a description + the fixed code.
                    # We need to extract the Verilog from the response and use it.
                    extracted_code = self._extract_verilog_from_response(fixed_code)
                    if extracted_code:
                        logger.info(f"Reflexion applied fixed code ({len(extracted_code)} chars)")
                        # Re-check the LLM-fixed code
                        recheck_obs = self.tool_registry.execute(
                            "check_syntax", code=extracted_code
                        )
                        if recheck_obs.success:
                            result.verilog_code = extracted_code
                            result.diagnostics["syntax_pass"] = True
                            result.diagnostics["reflexion_fix_applied"] = True
                            logger.info(f"Reflexion fix succeeded on attempt {attempt + 1}")
                            return result
                        else:
                            logger.warning(f"Reflexion fix also failed: {recheck_obs.content[:200]}")
                            result.error_messages.append(
                                f"Reflexion fix failed: {recheck_obs.content[:200]}"
                            )
                            # Continue loop with the fixed code as new baseline
                            result.verilog_code = extracted_code
                    else:
                        logger.warning("Reflexion did not produce valid Verilog code")

        logger.warning("All code attempts failed")
        return result

    @staticmethod
    def _extract_verilog_from_response(text: str) -> Optional[str]:
        """Extract Verilog module from LLM reflexion response.

        The LLM may return a mix of explanation text and code.
        We extract the complete module block.
        """
        # Look for module ... endmodule block
        import re
        match = re.search(r'(module\s+\w+.*?endmodule)', text, re.DOTALL)
        if match:
            return match.group(1)
        return None

    def _stage_judge(self, result: GenerationResult) -> GenerationResult:
        """Stage 4: Validate code quality."""
        result.pipeline_stage = PipelineStage.JUDGE
        logger.info("Stage 4: Judging code...")
        
        if not result.verilog_code:
            return result
        
        # Run comprehensive evaluation
        evaluation = self.judge.evaluate(result.verilog_code)
        result.diagnostics.update(evaluation)
        
        logger.info(f"Judge evaluation: {evaluation}")
        return result

    def _stage_reflexion(self, result: GenerationResult) -> GenerationResult:
        """Stage 5: Fix issues identified by judge."""
        result.pipeline_stage = PipelineStage.REFLEXION
        logger.info("Stage 5: Reflexion - proposing fixes...")
        
        if not result.verilog_code or not result.error_messages:
            return result
        
        # Aggregate error information
        error_info = "\n".join(result.error_messages[-3:])  # Last 3 errors
        
        # Propose fix
        fix = self.reflexion.propose_fix(
            original_code=result.verilog_code,
            error_info=error_info,
            plan_invariants=result.selected_plan
        )
        
        logger.info(f"Reflexion fix: {fix[:300]}...")
        result.diagnostics["reflexion_fix"] = fix
        
        return result

    def _stage_debug(self, result: GenerationResult) -> GenerationResult:
        """Stage 6: Debug functional failures."""
        result.pipeline_stage = PipelineStage.DEBUG
        logger.info("Stage 6: Debugging functional failures...")
        
        if not result.verilog_code or not result.testbench_code:
            return result
        
        # Run debug iterations
        debug_result = self.debug.debug_failure(
            dut_code=result.verilog_code,
            testbench_code=result.testbench_code,
            max_iterations=self.max_debug_iterations
        )
        
        result.diagnostics["debug_result"] = debug_result
        logger.info(f"Debug result: {debug_result[:300]}...")
        
        return result

    def _save_result(self, result: GenerationResult) -> str:
        """Save the generation result to disk."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Save Verilog code
        v_file = self.output_dir / f"design_{timestamp}.v"
        if result.verilog_code:
            with open(v_file, "w") as f:
                f.write("// VerilogMaker Generated Code\n")
                f.write(f"// Specification: {result.specification}\n")
                f.write(f"// Timestamp: {result.timestamp}\n")
                f.write(f"// Success: {result.success}\n")
                f.write("//\n\n")
                f.write(result.verilog_code)
            logger.info(f"Saved Verilog to {v_file}")
        
        # Save metadata
        meta_file = self.output_dir / f"metadata_{timestamp}.json"
        with open(meta_file, "w") as f:
            json.dump(result.to_dict(), f, indent=2)
        
        return str(v_file)

    def check_ollama_connection(self) -> bool:
        """Verify Ollama is running and model is available.

        Makes a single API call to list_models() which also verifies connectivity.
        """
        try:
            models = self.llm_client.list_models()
        except Exception:
            logger.error("Cannot connect to Ollama server")
            return False

        if self.model not in models:
            logger.warning(
                f"Model '{self.model}' not found in Ollama. "
                f"Available models: {models}"
            )
            logger.info(f"Pull the model with: ollama pull {self.model}")
            return False

        logger.info(f"Connected to Ollama with model: {self.model}")
        return True
