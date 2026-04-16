"""
Core ReAct Agent Engine - Thought-Action-Observation Loop

Implements the ReAct framework (Synergizing Reasoning and Acting) for Verilog generation.
Based on the MAKER paper's Massively Decomposed Agentic Processes (MDAPs) approach
with focused microagents and localized validation.
"""

from abc import ABC, abstractmethod
from typing import Any, Optional
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class ActionType(Enum):
    """Types of actions a ReAct agent can take."""
    GENERATE_CODE = "generate_code"
    CHECK_SYNTAX = "check_syntax"
    SIMULATE = "simulate"
    RETRIEVE_KNOWLEDGE = "retrieve_knowledge"
    REFLECT = "reflect"
    PLAN = "plan"
    DEBUG = "debug"
    TERMINATE = "terminate"


class Action:
    """Represents an action in the ReAct loop."""
    def __init__(self, action_type: ActionType, parameters: dict[str, Any], tool_name: Optional[str] = None):
        self.action_type = action_type
        self.parameters = parameters
        self.tool_name = tool_name

    def __repr__(self):
        return f"Action(type={self.action_type.value}, tool={self.tool_name})"


class Observation:
    """Result from executing an action."""
    def __init__(self, success: bool, content: str, metadata: Optional[dict] = None):
        self.success = success
        self.content = content
        self.metadata = metadata or {}

    def __repr__(self):
        status = "OK" if self.success else "FAIL"
        return f"Observation({status}: {self.content[:100]}...)"


class Thought:
    """Reasoning trace from the agent."""
    def __init__(self, reasoning: str, next_step: str, confidence: float = 0.0):
        self.reasoning = reasoning
        self.next_step = next_step
        self.confidence = confidence

    def __repr__(self):
        return f"Thought(reasoning='{self.reasoning[:80]}...', next={self.next_step})"


class ReActStep:
    """A single step in the ReAct loop containing Thought, Action, Observation."""
    def __init__(self, thought: Thought, action: Optional[Action] = None, observation: Optional[Observation] = None):
        self.thought = thought
        self.action = action
        self.observation = observation

    def __repr__(self):
        parts = [f"Thought: {self.thought.reasoning[:60]}"]
        if self.action:
            parts.append(f"Action: {self.action}")
        if self.observation:
            parts.append(f"Obs: {self.observation.content[:60]}")
        return " | ".join(parts)


class ToolRegistry:
    """Registry for tools available to ReAct agents."""
    def __init__(self):
        self._tools: dict[str, Any] = {}

    def register(self, name: str, tool: Any):
        self._tools[name] = tool

    def get(self, name: str) -> Optional[Any]:
        return self._tools.get(name)

    def list_tools(self) -> list[str]:
        return list(self._tools.keys())

    def has(self, name: str) -> bool:
        return name in self._tools

    def execute(self, name: str, **kwargs) -> Observation:
        tool = self.get(name)
        if tool is None:
            return Observation(success=False, content=f"Tool '{name}' not found")
        try:
            # Normalize parameter names: some tools expect 'code' specifically
            normalized = dict(kwargs)
            if "verilog" in normalized and "code" not in normalized:
                normalized["code"] = normalized.pop("verilog")
            if "verilog_code" in normalized and "code" not in normalized:
                normalized["code"] = normalized.pop("verilog_code")
            if "content" in normalized and "code" not in normalized:
                # If the only param is 'content' and tool needs 'code', map it
                result = tool.execute(**normalized)
                if isinstance(result, Observation):
                    return result
                return Observation(success=True, content=str(result))

            result = tool.execute(**normalized)
            if isinstance(result, Observation):
                return result
            return Observation(success=True, content=str(result))
        except TypeError as e:
            # If tool.execute() still got wrong params, try passing code directly
            if "code" in kwargs:
                try:
                    result = tool.execute(kwargs["code"])
                    if isinstance(result, Observation):
                        return result
                    return Observation(success=True, content=str(result))
                except Exception:
                    pass
            return Observation(success=False, content=f"Tool error: {str(e)}")
        except Exception as e:
            return Observation(success=False, content=f"Tool error: {str(e)}")


class BaseReActAgent(ABC):
    """
    Abstract base class for ReAct agents.
    
    Implements the Thought-Action-Observation cycle:
    1. Thought: Agent reasons about what to do next
    2. Action: Agent decides and executes an action using a tool
    3. Observation: Agent observes the result
    4. Repeat until task completion or max steps reached
    
    Inspired by: "ReAct: Synergizing Reasoning and Acting in Language Models"
    and the MAKER paper's microagent decomposition approach.
    """
    
    def __init__(
        self,
        name: str,
        role: str,
        llm_client: Any,
        tool_registry: ToolRegistry,
        max_steps: int = 10,
        model: str = "gemma4:e4b"
    ):
        self.name = name
        self.role = role
        self.llm_client = llm_client
        self.tools = tool_registry
        self.max_steps = max_steps
        self.model = model
        self.history: list[ReActStep] = []
        self.context: str = ""

    @abstractmethod
    def get_system_prompt(self) -> str:
        """Get the system prompt defining the agent's role and capabilities."""
        pass

    @abstractmethod
    def parse_thought(self, llm_output: str) -> Thought:
        """Parse the LLM output to extract the agent's reasoning (Thought)."""
        pass

    @abstractmethod
    def parse_action(self, llm_output: str) -> Optional[Action]:
        """Parse the LLM output to extract the action to take."""
        pass

    def _build_prompt(self, task: str, observations: list[Observation]) -> str:
        """Build the prompt for the LLM including context and history."""
        prompt_parts = []
        # System prompt is passed separately to llm_client.generate() as `system`
        prompt_parts.append(f"\n## Task\n{task}\n")

        if self.context:
            prompt_parts.append(f"\n## Context\n{self.context}\n")

        # Add history of ReAct steps
        if self.history:
            prompt_parts.append("\n## Previous Steps\n")
            for i, step in enumerate(self.history):
                prompt_parts.append(f"Step {i+1}:")
                prompt_parts.append(f"  Thought: {step.thought.reasoning}")
                if step.action:
                    prompt_parts.append(f"  Action: {step.action.action_type.value}({step.action.parameters})")
                if step.observation:
                    status = "Success" if step.observation.success else "Failed"
                    prompt_parts.append(f"  Observation [{status}]: {step.observation.content}")
                prompt_parts.append("")

        # Add recent observations
        if observations:
            prompt_parts.append("\n## Latest Observations\n")
            for obs in observations:
                status = "Success" if obs.success else "Failed"
                prompt_parts.append(f"[{status}] {obs.content}")

        prompt_parts.append("\n## Next Step\n")
        prompt_parts.append("Think about what to do next, then specify an action.")
        prompt_parts.append("Format: Thought: <reasoning> | Action: <tool_name>(<parameters>)")
        prompt_parts.append(f"When done, use: Action: terminate({{\"result\": \"<your final output>\"}})")

        return "\n".join(prompt_parts)

    def step(self, task: str, observations: list[Observation]) -> ReActStep:
        """
        Execute one ReAct step: Thought -> Action -> Observation.

        Returns a ReActStep containing the thought, action taken, and observation.
        """
        # Build prompt (system prompt passed separately to avoid duplication)
        prompt = self._build_prompt(task, observations)

        # Get LLM response (Thought + Action)
        llm_output = self.llm_client.generate(
            prompt=prompt,
            model=self.model,
            system=self.get_system_prompt()
        )

        # Parse Thought
        thought = self.parse_thought(llm_output)

        # Parse Action
        action = self.parse_action(llm_output)

        # Execute Action and get Observation
        observation = None
        if action and action.tool_name:
            observation = self.tools.execute(
                action.tool_name,
                **action.parameters
            )

        # Create step record
        step = ReActStep(thought=thought, action=action, observation=observation)
        self.history.append(step)

        logger.debug(f"Agent '{self.name}' step: {step}")
        return step

    def run(self, task: str, initial_context: str = "") -> list[ReActStep]:
        """
        Run the full ReAct loop until task completion or max steps.

        This implements the microagent pattern from the MAKER paper:
        - Each agent has a narrow, well-defined scope
        - Steps are validated locally before proceeding
        - Errors are contained and don't propagate

        Args:
            task: The task description for this agent
            initial_context: Additional context (retrieved knowledge, specs, etc.)

        Returns:
            List of all ReActSteps taken during execution
        """
        self.context = initial_context
        self.history = []

        logger.info(f"Agent '{self.name}' starting task: {task[:100]}...")

        all_observations: list[Observation] = []

        for step_num in range(self.max_steps):
            # Execute one step
            step = self.step(task, all_observations)

            # Check if agent signaled termination (by action_type OR tool_name)
            is_terminate = (
                step.action
                and (
                    step.action.action_type == ActionType.TERMINATE
                    or (step.action.tool_name and step.action.tool_name.lower() == "terminate")
                )
            )
            if is_terminate:
                logger.info(f"Agent '{self.name}' terminated at step {step_num + 1}")
                # Store the final result as an observation so get_final_output() can retrieve it
                result_content = str(step.action.parameters.get(
                    "result",
                    step.action.parameters.get(
                        "plan",
                        step.action.parameters.get(
                            "code",
                            step.action.parameters.get("fix", "")
                        )
                    )
                ))
                step.observation = Observation(success=True, content=result_content)
                break

            if step.observation:
                all_observations.append(step.observation)

            # Log progress on last step
            if step_num == self.max_steps - 1:
                logger.warning(
                    f"Agent '{self.name}' reached max steps ({self.max_steps}) "
                    f"without explicit termination. Using last response as output."
                )

        return self.history

    def get_final_output(self) -> Optional[str]:
        """Extract the final output from the agent's execution."""
        # Look for the observation set on a TERMINATE step
        for step in reversed(self.history):
            is_terminate = (
                step.action
                and (
                    step.action.action_type == ActionType.TERMINATE
                    or (step.action.tool_name and step.action.tool_name.lower() == "terminate")
                )
            )
            if is_terminate and step.observation and step.observation.content:
                return step.observation.content

        # Fallback: return the raw LLM output from the last step
        if self.history:
            last_step = self.history[-1]
            # If there was an action but no observation, return the action parameters
            if last_step.action and last_step.action.parameters:
                return str(last_step.action.parameters.get(
                    "result",
                    last_step.action.parameters.get(
                        "plan",
                        last_step.action.parameters.get(
                            "code",
                            last_step.action.parameters.get("fix", str(last_step.action.parameters))
                        )
                    )
                ))
        return None
