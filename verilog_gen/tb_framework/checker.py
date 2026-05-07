"""
Protocol-level simulation output checker.

Parses simulation stdout for both generic assertion failures (``FAIL:`` lines)
and protocol-specific violations detected in the simulation output.
"""

from __future__ import annotations

import re
from typing import List


def parse_protocol_failures(sim_output: str, protocol: str = "") -> List[str]:
    """
    Extract failure messages from simulation output.

    Collects:
    - Any line starting with ``FAIL:`` (testbench assertion failures).
    - Protocol-specific error patterns based on ``protocol``.

    Args:
        sim_output: Full stdout captured from the simulation run.
        protocol:   Optional IP protocol name (``"i2c"``, ``"uart"``, etc.)
                    for enabling protocol-specific pattern matching.

    Returns:
        List of failure message strings.  Empty list means no failures found.
    """
    failures: List[str] = []

    for line in sim_output.splitlines():
        stripped = line.strip()
        if stripped.startswith("FAIL:"):
            failures.append(stripped)

    if protocol == "i2c":
        failures.extend(_i2c_failures(sim_output))

    # Deduplicate while preserving order.
    seen: set = set()
    result: List[str] = []
    for f in failures:
        if f not in seen:
            seen.add(f)
            result.append(f)
    return result


# ── Protocol-specific patterns ────────────────────────────────────────────────

def _i2c_failures(sim_output: str) -> List[str]:
    """Detect I2C protocol violations in simulation output."""
    failures: List[str] = []
    patterns = [
        (r"no\s+ack", "I2C protocol violation: missing ACK from slave"),
        (r"bus\s+stuck", "I2C protocol violation: bus stuck (SDA or SCL held low)"),
        (r"arbitration\s+lost", "I2C protocol violation: arbitration lost"),
        (r"timeout.*scl", "I2C protocol violation: SCL timeout (clock stretching exceeded)"),
        (r"nak\s+received", "I2C protocol violation: unexpected NAK received"),
    ]
    lower = sim_output.lower()
    for pattern, message in patterns:
        if re.search(pattern, lower):
            failures.append(message)
    return failures
