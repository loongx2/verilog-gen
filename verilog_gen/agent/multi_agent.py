"""
Multi-Agent System for Verilog Generation.

Simplified pipeline: Generate → Verify → Reflexion (fix errors).
Removed: PlannerAgent, JudgeAgent.
"""

import json
import re
import logging
from typing import Optional, Any

from verilog_gen.agent.react_engine import (
    BaseReActAgent, Thought, Action, Observation, ActionType, ToolRegistry
)
from verilog_gen.prompts.templates import (
    CODER_SYSTEM_PROMPT,
    REFLEXION_SYSTEM_PROMPT,
    DEBUG_SYSTEM_PROMPT,
    TESTBENCH_SYSTEM_PROMPT,
    TESTBENCH_REFLEXION_PROMPT,
    DECOMPOSITION_SYSTEM_PROMPT,
)
from verilog_gen.tools.module_parser import ModuleInterface

logger = logging.getLogger(__name__)


class CoderAgent(BaseReActAgent):
    """
    Generates production-quality Verilog code from a specification.

    Direct generation with built-in syntax checking via tools.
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
        # Greedy (.+) captures to the LAST ) — Verilog has parens inside JSON
        action_match = re.search(r"Action:\s*(\w+)\((.+)\)", llm_output, re.DOTALL)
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

    def generate_code(self, specification: str) -> str:
        """
        Generate Verilog code from a specification.

        Uses a direct LLM call rather than the ReAct loop to avoid
        the brittle Verilog-inside-JSON encoding problem that breaks
        Action: terminate({"result": "...code..."}) parsing.

        Args:
            specification: Module specification

        Returns:
            Generated Verilog code
        """
        return self.llm_client.generate(
            prompt=specification,
            model=self.model,
            system=self.get_system_prompt()
        )

    def decompose_spec(
        self,
        specification: str,
        decomposition_client: Any = None,
        decomposition_model: str | None = None,
    ) -> list[dict]:
        """Decompose a specification into sub-module specs.

        Calls the LLM with :data:`DECOMPOSITION_SYSTEM_PROMPT` and parses
        the JSON response.  Falls back to an empty list (meaning "no
        decomposition — use single-module flow") on parse failure.

        Args:
            specification: Natural-language module specification.
            decomposition_client: LLM client for decomposition (defaults to
                ``self.llm_client``).  In hybrid mode the caller passes the
                Gemini client for JSON reliability.
            decomposition_model: Model override for the decomposition call.

        Returns:
            A list of sub-module dicts (each with ``name``, ``description``,
            ``ports``, ``parameters``).  Empty list means "do not decompose".
        """
        client = decomposition_client or self.llm_client
        model = decomposition_model or self.model

        raw = client.generate(
            prompt=specification,
            model=model,
            system=DECOMPOSITION_SYSTEM_PROMPT,
            max_tokens=4096,
        )

        # Strip markdown fences / thinking tags
        raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
        raw = re.sub(r"<thinking>.*?</thinking>", "", raw, flags=re.DOTALL)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.rsplit("```", 1)[0].strip()

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("decompose_spec: failed to parse JSON — falling back to single module")
            return []

        if not isinstance(data, dict):
            logger.warning("decompose_spec: response is not a dict — falling back")
            return []

        if not data.get("decompose", False):
            logger.info("decompose_spec: LLM decided not to decompose")
            return []

        modules = data.get("modules", [])
        if not isinstance(modules, list) or len(modules) < 2:
            logger.warning("decompose_spec: need >= 2 modules for decomposition — falling back")
            return []

        # Validate each module has at least name and description
        for m in modules:
            if not isinstance(m, dict) or "name" not in m or "description" not in m:
                logger.warning("decompose_spec: invalid module entry %s — falling back", m)
                return []

        logger.info(
            "decompose_spec: decomposed into %d modules: %s",
            len(modules),
            [m["name"] for m in modules],
        )
        return modules


class ReflexionAgent(BaseReActAgent):
    """
    Analyzes failures and proposes targeted repairs.

    Responsibilities:
    - Analyze failed syntax/simulation results
    - Identify root causes from error messages
    - Propose specific code fixes
    - Learn from previous attempts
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
        # Greedy (.+) captures to the LAST ) — Verilog has parens inside JSON
        action_match = re.search(r"Action:\s*(\w+)\((.+)\)", llm_output, re.DOTALL)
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

    def propose_fix(self, original_code: str, error_info: str, plan_invariants: str = "") -> str:
        """
        Propose a fix for failed code.

        Args:
            original_code: Original Verilog code
            error_info: Error information from syntax checker / simulation
            plan_invariants: Design constraints (not used in simplified pipeline)

        Returns:
            Proposed fix description or fixed code
        """
        self.failure_history.append({
            "code": original_code,
            "error": error_info
        })

        task = (
            f"ERROR MESSAGES:\n{error_info}\n\n"
            f"ORIGINAL CODE:\n{original_code}"
        )

        # Direct LLM call — avoid ReAct-loop JSON encoding issues
        return self.llm_client.generate(
            prompt=task,
            model=self.model,
            system=self.get_system_prompt(),
            max_tokens=8192,
        )


class DebugAgent(BaseReActAgent):
    """
    Debugs functional mismatches through simulation and AST tracing.

    Responsibilities:
    - Run simulation with testbench
    - Trace failing signals to root cause
    - Identify suspect bug cone
    - Propose and apply fixes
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
        # Greedy (.+) captures to the LAST ) — Verilog has parens inside JSON
        action_match = re.search(r"Action:\s*(\w+)\((.+)\)", llm_output, re.DOTALL)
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

    def debug_failure(self, dut_code: str, testbench_code: str, failing_signal: str = "unknown", max_iterations: int = 5, error_context: str = "") -> str:
        """
        Debug a functional failure iteratively.

        Args:
            dut_code: Device under test code
            testbench_code: Testbench code
            failing_signal: Known failing signal (if available)
            max_iterations: Maximum debug iterations
            error_context: Compile/assertion/sim output context

        Returns:
            Debug result
        """
        error_block = ""
        if error_context:
            error_block = f"""
        SIMULATION ERRORS:
        {error_context}
        """
        task = f"""
        Debug the following functional failure:

        DUT CODE:
        {dut_code}

        TESTBENCH:
        {testbench_code}

        FAILING SIGNAL: {failing_signal}
        {error_block}
        Run simulation, trace the failure, then output the COMPLETE corrected
        Verilog module (from `module` to `endmodule`) inside a ```verilog ... ```
        code fence as your Final Answer. Do NOT output only explanations — the
        Final Answer MUST contain the corrected module.
        """

        self.run(task)
        return self.get_final_output() or ""


class TestbenchAgent(BaseReActAgent):
    """
    Generates self-checking Verilog testbenches for a given DUT.

    Mirrors CoderAgent: direct LLM call, no ReAct loop, to avoid
    the brittle Verilog-inside-JSON encoding problem.

    Depends on:
      - Task 1: ModuleInterface / parse_module
      - Task 3: TESTBENCH_SYSTEM_PROMPT
      - Task 4: TESTBENCH_REFLEXION_PROMPT (used in fix_testbench)
    """

    def __init__(self, llm_client: Any, tool_registry: ToolRegistry, **kwargs):
        super().__init__(
            name="Testbench",
            role="Verilog Verification Engineer",
            llm_client=llm_client,
            tool_registry=tool_registry,
            **kwargs
        )

    def get_system_prompt(self) -> str:
        return TESTBENCH_SYSTEM_PROMPT

    # ── Required BaseReActAgent abstract methods (not used — direct call only) ──

    def parse_thought(self, llm_output: str) -> Thought:
        thought_match = re.search(r"Thought:\s*(.+?)(?:\n|$)", llm_output)
        reasoning = thought_match.group(1) if thought_match else "Writing testbench"
        return Thought(reasoning=reasoning, next_step="Testbench generation")

    def parse_action(self, llm_output: str) -> Optional[Action]:
        return Action(
            action_type=ActionType.TERMINATE,
            parameters={"code": llm_output},
            tool_name=None,
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def generate_testbench(
        self,
        dut_code: str,
        specification: str,
        module_info: Optional[ModuleInterface] = None,
    ) -> str:
        """Generate a self-checking testbench for *dut_code*.

        Args:
            dut_code: Complete Verilog source of the DUT module.
            specification: Natural-language description of DUT behaviour.
            module_info: Optional pre-parsed :class:`ModuleInterface`.
                If *None*, the method calls ``parse_module(dut_code)``
                internally so callers need not parse separately.

        Returns:
            A complete ``module tb; ... endmodule`` Verilog string.
        """
        if module_info is None:
            from verilog_gen.tools.module_parser import parse_module
            try:
                module_info = parse_module(dut_code)
            except ValueError:
                logger.warning("TestbenchAgent: parse_module failed; proceeding without interface info")
                module_info = None

        interface_block = (
            f"DUT INTERFACE:\n{module_info.format_for_prompt()}\n\n"
            if module_info is not None
            else ""
        )

        # Extract parameter/localparam declarations from the DUT body so the
        # LLM knows timing constants (e.g. BIT_COUNTER=434) and uses them
        # for clock-cycle delay calculations in the testbench.
        params_block = ""
        if dut_code:
            param_lines = [
                line.strip().rstrip(";")
                for line in dut_code.splitlines()
                if re.match(r"\s*(local)?param(eter)?\b", line)
            ]
            if param_lines:
                params_block = "DUT PARAMETERS:\n" + "\n".join(param_lines) + "\n\n"

        prompt = (
            f"{interface_block}"
            f"{params_block}"
            f"SPECIFICATION:\n{specification}"
        )

        return self.llm_client.generate(
            prompt=prompt,
            model=self.model,
            system=self.get_system_prompt(),
            max_tokens=8192,
        )

    def fix_testbench(
        self,
        dut_code: str,
        testbench_code: str,
        error_info: str,
        module_info: Optional[ModuleInterface] = None,
        specification: str = "",
    ) -> str:
        """Repair a broken testbench using the reflexion prompt.

        Args:
            dut_code: Original DUT Verilog source.
            testbench_code: Broken testbench that produced *error_info*.
            error_info: Compiler / simulator error messages.
            module_info: Optional pre-parsed :class:`ModuleInterface`.

        Returns:
            A repaired ``module tb; ... endmodule`` Verilog string.
        """
        if module_info is None:
            from verilog_gen.tools.module_parser import parse_module
            try:
                module_info = parse_module(dut_code)
            except ValueError:
                module_info = None

        interface_block = (
            f"DUT INTERFACE:\n{module_info.format_for_prompt()}\n\n"
            if module_info is not None
            else ""
        )

        spec_block = f"SPECIFICATION:\n{specification}\n\n" if specification else ""

        prompt = (
            f"{interface_block}"
            f"{spec_block}"
            f"ERROR MESSAGES:\n{error_info}\n\n"
            f"BROKEN TESTBENCH:\n{testbench_code}\n\n"
            f"DUT CODE:\n{dut_code[:3000]}"
        )

        return self.llm_client.generate(
            prompt=prompt,
            model=self.model,
            system=TESTBENCH_REFLEXION_PROMPT,
            max_tokens=8192,
        )
