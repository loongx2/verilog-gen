"""
Call Graph Framework for multi-agent Verilog generation.

Provides a DAG-based orchestration model where:
- Each node is an AgentNode wrapping an agent method or tool
- Edges between nodes are conditional (evaluated on the shared GraphContext)
- Execution traverses the DAG until a terminal node or max_steps is reached

Typical usage::

    graph = CallGraph()
    graph.add_node(AgentNode("generate", ..., agent_or_fn=coder.generate_code, ...))
    graph.add_node(AgentNode("check", ...))
    graph.add_edge("generate", "check")
    graph.set_entry("generate")
    ctx = graph.execute({"spec": "...", "errors": []})
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# GraphContext
# ---------------------------------------------------------------------------

class GraphContext(dict):
    """
    Shared state dictionary passed between nodes during graph execution.

    Extra metadata (current_node, visit_counts) is stored under reserved keys
    that begin with "_graph_".
    """

    def __init__(self, initial: Optional[Dict[str, Any]] = None):
        super().__init__(initial or {})
        self.setdefault("_graph_current_node", "")
        self.setdefault("_graph_visit_counts", {})

    @property
    def current_node(self) -> str:
        return self["_graph_current_node"]

    @current_node.setter
    def current_node(self, name: str) -> None:
        self["_graph_current_node"] = name

    @property
    def visit_counts(self) -> Dict[str, int]:
        return self["_graph_visit_counts"]

    def increment(self, node_name: str) -> int:
        """Increment visit count for *node_name* and return the new count."""
        counts = self["_graph_visit_counts"]
        counts[node_name] = counts.get(node_name, 0) + 1
        return counts[node_name]

    def visits(self, node_name: str) -> int:
        """Return how many times *node_name* has been executed (0 if never)."""
        return self["_graph_visit_counts"].get(node_name, 0)


# ---------------------------------------------------------------------------
# AgentNode
# ---------------------------------------------------------------------------

@dataclass
class AgentNode:
    """
    A single node in the call graph.

    Attributes:
        name:        Unique identifier used in edge definitions.
        role:        Human-readable role label (e.g. "generate", "syntax_fix").
        input_keys:  Keys to extract from GraphContext and pass to agent_or_fn.
        output_keys: Keys whose values are written back into GraphContext after
                     agent_or_fn returns.  The callable must return either:
                     - a single value (mapped to output_keys[0]), or
                     - a dict mapping output_key → value.
        agent_or_fn: The callable to invoke.  Receives keyword arguments whose
                     names match *input_keys*.
        model_type:  One of "local", "online", "tool", "pure" (informational).
    """
    name: str
    role: str
    input_keys: List[str]
    output_keys: List[str]
    agent_or_fn: Callable
    model_type: str = "pure"   # "local" | "online" | "tool" | "pure"


# ---------------------------------------------------------------------------
# ConditionalEdge
# ---------------------------------------------------------------------------

@dataclass
class ConditionalEdge:
    """
    A directed edge between two nodes, optionally gated by a condition.

    Attributes:
        source:    Name of the source AgentNode.
        target:    Name of the target AgentNode.
        condition: Callable that receives the current GraphContext and returns
                   True if this edge should be followed.  ``None`` means
                   unconditional (always followed).
        label:     Optional human-readable label for debugging / visualisation.
    """
    source: str
    target: str
    condition: Optional[Callable[[GraphContext], bool]] = None
    label: str = ""


# ---------------------------------------------------------------------------
# CallGraph
# ---------------------------------------------------------------------------

class CallGraph:
    """
    Directed Acyclic (or looping) graph of AgentNodes connected by
    ConditionalEdges.

    Execution is sequential: at each step the current node is executed,
    its outputs are merged into the shared GraphContext, then the first
    matching outgoing edge is followed to select the next node.

    A node with no matching outgoing edge is a terminal node — execution ends.
    """

    def __init__(self) -> None:
        self._nodes: Dict[str, AgentNode] = {}
        self._edges: Dict[str, List[ConditionalEdge]] = {}   # source → [edges]
        self._entry: Optional[str] = None

    # ------------------------------------------------------------------
    # Graph construction
    # ------------------------------------------------------------------

    def add_node(self, node: AgentNode) -> "CallGraph":
        """Register a node. Returns self for chaining."""
        if node.name in self._nodes:
            raise ValueError(f"Node '{node.name}' already registered.")
        self._nodes[node.name] = node
        self._edges.setdefault(node.name, [])
        return self

    def add_edge(
        self,
        source: str,
        target: str,
        condition: Optional[Callable[[GraphContext], bool]] = None,
        label: str = "",
    ) -> "CallGraph":
        """Add a directed edge from *source* to *target*. Returns self."""
        self._edges.setdefault(source, [])
        self._edges[source].append(ConditionalEdge(source, target, condition, label))
        return self

    def set_entry(self, node_name: str) -> "CallGraph":
        """Set the entry (start) node. Returns self."""
        if node_name not in self._nodes:
            raise ValueError(f"Entry node '{node_name}' not found.")
        self._entry = node_name
        return self

    # ------------------------------------------------------------------
    # Visualisation helper
    # ------------------------------------------------------------------

    def describe(self) -> str:
        """Return a human-readable summary of the graph topology."""
        lines = ["CallGraph topology:"]
        for name, node in self._nodes.items():
            marker = " [ENTRY]" if name == self._entry else ""
            lines.append(f"  {name} ({node.model_type}){marker}")
            for edge in self._edges.get(name, []):
                cond = f" if ({edge.label or 'condition'})" if edge.condition else ""
                lines.append(f"    → {edge.target}{cond}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    def execute(
        self,
        initial_context: Dict[str, Any],
        max_total_steps: int = 50,
    ) -> GraphContext:
        """
        Execute the call graph from the entry node.

        Args:
            initial_context: Seed values for GraphContext (e.g. spec, errors).
            max_total_steps: Hard cap on total node executions to prevent
                             infinite loops.

        Returns:
            The final GraphContext containing all outputs produced during
            execution.

        Raises:
            RuntimeError: If no entry node is set.
        """
        if self._entry is None:
            raise RuntimeError("No entry node set. Call set_entry() first.")

        ctx = GraphContext(initial_context)
        current_name = self._entry
        steps = 0

        while current_name and steps < max_total_steps:
            node = self._nodes.get(current_name)
            if node is None:
                logger.error("Node '%s' not found in graph — stopping.", current_name)
                break

            ctx.current_node = current_name
            ctx.increment(current_name)
            steps += 1

            logger.info(
                "[CallGraph] step=%d  node=%s (%s)  visits=%d",
                steps, current_name, node.model_type, ctx.visits(current_name),
            )

            # ---- Call the node function --------------------------------
            try:
                kwargs = {k: ctx.get(k) for k in node.input_keys}
                result = node.agent_or_fn(**kwargs)
            except Exception as exc:
                logger.exception(
                    "[CallGraph] node '%s' raised an exception: %s", current_name, exc
                )
                ctx[f"_error_{current_name}"] = str(exc)
                # Try to find an error edge; if none, stop.
                result = None

            # ---- Write outputs back into context -----------------------
            if result is not None:
                if isinstance(result, dict):
                    for k in node.output_keys:
                        if k in result:
                            ctx[k] = result[k]
                        else:
                            logger.warning(
                                "[CallGraph] node '%s' did not return key '%s'.",
                                current_name, k,
                            )
                elif len(node.output_keys) == 1:
                    ctx[node.output_keys[0]] = result
                else:
                    logger.warning(
                        "[CallGraph] node '%s' returned a single value but declared "
                        "%d output_keys. Assigning to first key only.",
                        current_name, len(node.output_keys),
                    )
                    ctx[node.output_keys[0]] = result

            # ---- Select next node via conditional edges ----------------
            next_name: Optional[str] = None
            for edge in self._edges.get(current_name, []):
                if edge.condition is None or edge.condition(ctx):
                    next_name = edge.target
                    logger.debug(
                        "[CallGraph] edge %s → %s  (label=%r)",
                        current_name, edge.target, edge.label,
                    )
                    break

            if next_name is None:
                logger.info(
                    "[CallGraph] node '%s' is terminal — execution complete.", current_name
                )
            current_name = next_name

        if steps >= max_total_steps:
            logger.warning(
                "[CallGraph] max_total_steps=%d reached — execution halted.", max_total_steps
            )

        return ctx
