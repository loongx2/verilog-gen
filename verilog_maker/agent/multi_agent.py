"""
Multi-Agent System for Verilog Generation.

Implements the specialized agents from the HDLFORGE and VerilogCoder papers:
- PlannerAgent: Generates implementation strategies
- CoderAgent: Synthesizes Verilog code
- JudgeAgent: Validates code through compilation and linting
- ReflexionAgent: Analyzes failures and proposes fixes
- DebugAgent: Debugs functional mismatches
"""

import json
import re
import logging
from typing import Optional, Any

from verilog_maker.agent.react_engine import (
    BaseReActAgent, Thought, Action, Observation, ActionType, ToolRegistry
)
from verilog_maker.prompts.templates import (
    PLANNER_SYSTEM_PROMPT,
    CODER_SYSTEM_PROMPT,
    JUDGE_SYSTEM_PROMPT,
    REFLEXION_SYSTEM_PROMPT,
    DEBUG_SYSTEM_PROMPT
)

logger = logging.getLogger(__name__)


class PlannerAgent(BaseReActAgent):
    """
    Generates high-level implementation strategies for Verilog modules.
    
    Responsibilities:
    - Decompose specifications into sub-tasks
    - Generate diverse implementation plans
    - Identify module interfaces (ports, parameters)
    - Define FSM states and transitions (if applicable)
    
    Based on HDLFORGE's A_plan agent.
    """
    
    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Planner",
            role="Hardware Architecture Planner",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )
    
    def get_system_prompt(self) -> str:
        return PLANNER_SYSTEM_PROMPT
    
    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Analyzing specification"
        return Thought(reasoning=reasoning, next_step="Planning")
    
    def parse_action(self, llm_output: str) -> Optional[Action]:
        action_match = re.search(r"Action:\s*(\w+)\((.*?)\)", llm_output, re.DOTALL)
        if not action_match:
            return Action(
                action_type= ActionType.TERMINATE,
                parameters={"result": llm_output},
                tool_name=None
            )

        tool_name = action_match.group(1)
        params_str = action_match.group(2).strip()

        # Only recognize registered tools; treat unknown "actions" as termination
        if not self.tools.has(tool_name) and tool_name.lower() != "terminate":
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"result": llm_output},
                tool_name=None
            )

        # Try parsing as JSON directly first
        try:
            params = json.loads(params_str)
            if not isinstance(params, dict):
                params = {"content": params_str}
        except json.JSONDecodeError:
            # Fallback: wrap in braces
            try:
                params = json.loads("{" + params_str + "}")
            except json.JSONDecodeError:
                params = {"content": params_str}

        return Action(
            action_type=ActionType.PLAN,
            parameters=params,
            tool_name=tool_name
        )
    
    def generate_plans(self, specification: str, num_plans: int = 3) -> list[str]:
        """
        Generate multiple diverse implementation plans.
        
        Args:
            specification: Module specification
            num_plans: Number of diverse plans to generate
            
        Returns:
            List of implementation plans
        """
        plans = []
        
        for i in range(num_plans):
            task = f"""
            Generate implementation plan #{i+1} for the following specification:
            
            {specification}
            
            Provide a different approach focusing on:
            - Architecture style (FSM-based, pipeline, datapath-centric, etc.)
            - Resource utilization strategy
            - Timing considerations
            """
            
            history = self.run(task)
            final_output = self.get_final_output()
            if final_output:
                plans.append(final_output)
        
        return plans


class CoderAgent(BaseReActAgent):
    """
    Synthesizes Verilog code based on implementation plans.
    
    Responsibilities:
    - Generate Verilog code from plans
    - Follow coding standards and best practices
    - Ensure proper reset behavior, non-blocking assignments
    - Implement complete combinational logic with defaults
    
    Based on HDLFORGE's A_code agent.
    """
    
    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Coder",
            role="Verilog RTL Design Engineer",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )
    
    def get_system_prompt(self) -> str:
        return CODER_SYSTEM_PROMPT
    
    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Writing Verilog code"
        return Thought(reasoning=reasoning, next_step="Coding")
    
    def parse_action(self, llm_output: str) -> Optional[Action]:
        action_match = re.search(r"Action:\s*(\w+)\((.*?)\)", llm_output, re.DOTALL)
        if not action_match:
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"code": llm_output},
                tool_name=None
            )

        tool_name = action_match.group(1)
        params_str = action_match.group(2).strip()

        # Only recognize registered tools; treat unknown "actions" as termination
        if not self.tools.has(tool_name) and tool_name.lower() != "terminate":
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"code": llm_output},
                tool_name=None
            )

        # Try parsing as JSON directly first
        try:
            params = json.loads(params_str)
            if not isinstance(params, dict):
                params = {"code": params_str}
        except json.JSONDecodeError:
            # Fallback: wrap in braces
            try:
                params = json.loads("{" + params_str + "}")
            except json.JSONDecodeError:
                params = {"content": params_str}

        return Action(
            action_type=ActionType.GENERATE_CODE,
            parameters=params,
            tool_name=tool_name
        )
    
    def generate_code(
        self,
        specification: str,
        plan: str,
        retrieved_knowledge: str = ""
    ) -> str:
        """
        Generate Verilog code from a plan.
        
        Args:
            specification: Module specification
            plan: Implementation plan
            retrieved_knowledge: Relevant knowledge from vector DB
            
        Returns:
            Generated Verilog code
        """
        task = f"""
        Generate Verilog code based on:
        
        SPECIFICATION:
        {specification}
        
        IMPLEMENTATION PLAN:
        {plan}
        
        RETRIEVED KNOWLEDGE:
        {retrieved_knowledge}
        """
        
        context = f"""
        Verilog Design Checklist:
        - Synchronous active-high reset (or active-low with rst_n)
        - Non-blocking sequential assignments (<=) for sequential logic
        - Complete combinational logic with explicit defaults
        - Explicit FSM encodings (parameter or localparam)
        - Safe input sampling windows
        - Driven-to-constant unused outputs
        """
        
        self.run(task, initial_context=context)
        return self.get_final_output() or ""


class JudgeAgent(BaseReActAgent):
    """
    Validates Verilog code through compilation, linting, and smoke tests.
    
    Responsibilities:
    - Run compilation checks (iverilog/verilator)
    - Perform linting analysis
    - Execute smoke tests (short simulation cycles)
    - Score candidates for selection
    
    Based on HDLFORGE's A_judge agent.
    """
    
    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Judge",
            role="Verilog Code Validator and Quality Assessor",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )
    
    def get_system_prompt(self) -> str:
        return JUDGE_SYSTEM_PROMPT
    
    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Validating code"
        return Thought(reasoning=reasoning, next_step="Judging")
    
    def parse_action(self, llm_output: str) -> Optional[Action]:
        action_match = re.search(r"Action:\s*(\w+)\((.*?)\)", llm_output, re.DOTALL)
        if not action_match:
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"verdict": llm_output},
                tool_name=None
            )

        tool_name = action_match.group(1)
        params_str = action_match.group(2).strip()

        # Only recognize registered tools; treat unknown "actions" as termination
        if not self.tools.has(tool_name) and tool_name.lower() != "terminate":
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"verdict": llm_output},
                tool_name=None
            )

        # Try parsing as JSON directly first (LLM may output {"code": "..."})
        try:
            params = json.loads(params_str)
            if not isinstance(params, dict):
                params = {"code": params_str}
        except json.JSONDecodeError:
            # Fallback: wrap in braces for key-value format without outer braces
            try:
                params = json.loads("{" + params_str + "}")
            except json.JSONDecodeError:
                params = {"content": params_str}

        return Action(
            action_type=ActionType.CHECK_SYNTAX,
            parameters=params,
            tool_name=tool_name
        )
    
    def evaluate(self, code: str) -> dict:
        """
        Evaluate code quality through multiple checks.
        
        Args:
            code: Verilog code to evaluate
            
        Returns:
            Dictionary with evaluation metrics
        """
        task = f"""
        Evaluate the following Verilog code:
        
        {code}
        
        Run syntax checks, linting, and assess code quality.
        """
        
        self.run(task)
        
        # Get observations from the run
        observations = [
            step.observation for step in self.history
            if step.observation
        ]
        
        # Compile metrics
        metrics = {
            "syntax_pass": any(
                obs.success for obs in observations
                if obs.success
            ),
            "total_checks": len(observations),
            "observations": [obs.content for obs in observations]
        }
        
        return metrics


class ReflexionAgent(BaseReActAgent):
    """
    Analyzes failures and proposes targeted repairs.
    
    Responsibilities:
    - Analyze failed test/simulation results
    - Identify root causes from error messages
    - Propose specific code fixes
    - Learn from previous attempts
    
    Based on HDLFORGE's A_refl agent.
    """
    
    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Reflexion",
            role="Verilog Debug and Repair Specialist",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )
        self.failure_history = []
    
    def get_system_prompt(self) -> str:
        return REFLEXION_SYSTEM_PROMPT
    
    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Analyzing failure"
        return Thought(reasoning=reasoning, next_step="Reflexion")
    
    def parse_action(self, llm_output: str) -> Optional[Action]:
        action_match = re.search(r"Action:\s*(\w+)\((.*?)\)", llm_output, re.DOTALL)
        if not action_match:
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"fix": llm_output},
                tool_name=None
            )

        tool_name = action_match.group(1)
        params_str = action_match.group(2).strip()

        # Only recognize registered tools; treat unknown "actions" as termination
        if not self.tools.has(tool_name) and tool_name.lower() != "terminate":
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"fix": llm_output},
                tool_name=None
            )

        # Try parsing as JSON directly first
        try:
            params = json.loads(params_str)
            if not isinstance(params, dict):
                params = {"content": params_str}
        except json.JSONDecodeError:
            # Fallback: wrap in braces
            try:
                params = json.loads("{" + params_str + "}")
            except json.JSONDecodeError:
                params = {"content": params_str}

        return Action(
            action_type=ActionType.REFLECT,
            parameters=params,
            tool_name=tool_name
        )

    def propose_fix(
        self,
        original_code: str,
        error_info: str,
        plan_invariants: str = ""
    ) -> str:
        """
        Propose a fix for failed code.
        
        Args:
            original_code: Original Verilog code
            error_info: Error information from tests/simulation
            plan_invariants: Design constraints that must be maintained
            
        Returns:
            Proposed fix description
        """
        self.failure_history.append({
            "code": original_code,
            "error": error_info
        })
        
        task = f"""
        The following code failed with these errors:
        
        ERROR INFORMATION:
        {error_info}
        
        ORIGINAL CODE:
        {original_code}
        
        DESIGN INVARIANTS:
        {plan_invariants}
        
        Analyze the failure and propose a specific fix.
        """
        
        self.run(task)
        return self.get_final_output() or ""


class DebugAgent(BaseReActAgent):
    """
    Debugs functional mismatches through simulation and AST tracing.
    
    Responsibilities:
    - Run simulation with testbench
    - Trace failing signals to root cause
    - Identify suspect bug cone
    - Propose and apply fixes
    
    Based on VerilogCoder's Debug Agent.
    """
    
    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Debug",
            role="Verilog Functional Debug Engineer",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )
    
    def get_system_prompt(self) -> str:
        return DEBUG_SYSTEM_PROMPT
    
    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Debugging failure"
        return Thought(reasoning=reasoning, next_step="Debugging")
    
    def parse_action(self, llm_output: str) -> Optional[Action]:
        action_match = re.search(r"Action:\s*(\w+)\((.*?)\)", llm_output, re.DOTALL)
        if not action_match:
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"debug_result": llm_output},
                tool_name=None
            )

        tool_name = action_match.group(1)
        params_str = action_match.group(2).strip()

        # Only recognize registered tools; treat unknown "actions" as termination
        if not self.tools.has(tool_name) and tool_name.lower() != "terminate":
            return Action(
                action_type=ActionType.TERMINATE,
                parameters={"debug_result": llm_output},
                tool_name=None
            )

        # Try parsing as JSON directly first
        try:
            params = json.loads(params_str)
            if not isinstance(params, dict):
                params = {"content": params_str}
        except json.JSONDecodeError:
            # Fallback: wrap in braces
            try:
                params = json.loads("{" + params_str + "}")
            except json.JSONDecodeError:
                params = {"content": params_str}

        return Action(
            action_type=ActionType.DEBUG,
            parameters=params,
            tool_name=tool_name
        )

    def debug_failure(
        self,
        dut_code: str,
        testbench_code: str,
        failing_signal: str = "unknown",
        max_iterations: int = 5
    ) -> str:
        """
        Debug a functional failure iteratively.
        
        Args:
            dut_code: Device under test code
            testbench_code: Testbench code
            failing_signal: Known failing signal (if available)
            max_iterations: Maximum debug iterations
            
        Returns:
            Debug result
        """
        task = f"""
        Debug the following functional failure:
        
        DUT CODE:
        {dut_code}
        
        TESTBENCH:
        {testbench_code}
        
        FAILING SIGNAL: {failing_signal}
        
        Run simulation, trace the failure, and propose a fix.
        """
        
        self.run(task)
        return self.get_final_output() or ""
