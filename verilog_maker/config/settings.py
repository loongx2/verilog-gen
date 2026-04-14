"""
Configuration for VerilogMaker.
"""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    """Configuration for the VerilogMaker framework."""
    
    # LLM Configuration
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    model: str = os.getenv("VERILOG_MODEL", "gemma4:e4b")
    temperature: float = 0.7
    max_tokens: int = 4096
    
    # Pipeline Configuration
    max_plans: int = 3
    max_code_attempts: int = 5
    max_debug_iterations: int = 5
    agent_max_steps: int = 10
    
    # Output Configuration
    output_dir: str = "output"
    
    # Knowledge Base Configuration
    kb_persist: bool = True
    kb_dir: str = "knowledge_base"
    embedding_model: str = "all-MiniLM-L6-v2"
    
    # Tool Configuration
    syntax_checker_tool: str = "iverilog"  # or "verilator"
    simulation_cycles: int = 100
    
    # Logging
    log_level: str = "INFO"
    log_file: str = "verilog_maker.log"
    
    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables."""
        return cls(
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", cls.ollama_base_url),
            model=os.getenv("VERILOG_MODEL", cls.model),
            temperature=float(os.getenv("VERILOG_TEMPERATURE", cls.temperature)),
            max_tokens=int(os.getenv("VERILOG_MAX_TOKENS", cls.max_tokens)),
            max_plans=int(os.getenv("VM_MAX_PLANS", cls.max_plans)),
            max_code_attempts=int(os.getenv("VM_MAX_CODE_ATTEMPTS", cls.max_code_attempts)),
            max_debug_iterations=int(os.getenv("VM_MAX_DEBUG_ITERATIONS", cls.max_debug_iterations)),
            output_dir=os.getenv("VM_OUTPUT_DIR", cls.output_dir),
            log_level=os.getenv("VM_LOG_LEVEL", cls.log_level),
        )
    
    def to_dict(self) -> dict:
        """Convert configuration to dictionary."""
        return {
            "ollama_base_url": self.ollama_base_url,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "max_plans": self.max_plans,
            "max_code_attempts": self.max_code_attempts,
            "max_debug_iterations": self.max_debug_iterations,
            "output_dir": self.output_dir,
            "kb_persist": self.kb_persist,
            "kb_dir": self.kb_dir,
            "syntax_checker_tool": self.syntax_checker_tool,
            "log_level": self.log_level,
        }


# Default configuration instance
default_config = Config()
