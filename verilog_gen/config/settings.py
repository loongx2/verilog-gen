"""
Configuration for VerilogMaker.
"""

import os
from dataclasses import dataclass


@dataclass
class Config:
    """Configuration for the VerilogMaker framework."""

    # LLM Backend: 'gemini' (online), 'qwen' (all-online DashScope), 'ollama' (local), or 'hybrid'
    # hybrid: generation uses ollama_model locally, debug/reflexion uses cloud_provider online
    # qwen: shorthand for backend=gemini with cloud_provider=qwen3-coder-flash
    backend: str = os.getenv("VERILOG_BACKEND", "gemini")

    # Cloud provider: 'gemini' or 'qwen3-coder-flash' (DashScope)
    cloud_provider: str = os.getenv("CLOUD_PROVIDER", "gemini")

    # LLM Configuration
    model: str = os.getenv("VERILOG_MODEL", "gemini-2.5-flash")
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")   # local model for hybrid generation
    ollama_timeout: int = int(os.getenv("OLLAMA_TIMEOUT", "600"))   # seconds per Ollama request
    debug_model: str = os.getenv("DEBUG_MODEL", "gemini-2.5-flash")  # online model for hybrid debug

    # DashScope (qwen3-coder-flash) configuration
    dashscope_api_key: str = os.getenv("QWEN_API_KEY", "")
    dashscope_model: str = os.getenv("DASHSCOPE_MODEL", "qwen3-coder-flash")

    temperature: float = 0.7
    max_tokens: int = 4096

    # Pipeline Configuration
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
    log_file: str = "verilog_gen.log"

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables."""
        return cls(
            backend=os.getenv("VERILOG_BACKEND", cls.backend),
            cloud_provider=os.getenv("CLOUD_PROVIDER", cls.cloud_provider),
            model=os.getenv("VERILOG_MODEL", cls.model),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", cls.ollama_base_url),
            ollama_model=os.getenv("OLLAMA_MODEL", cls.ollama_model),
            ollama_timeout=int(os.getenv("OLLAMA_TIMEOUT", cls.ollama_timeout)),
            debug_model=os.getenv("DEBUG_MODEL", cls.debug_model),
            dashscope_api_key=os.getenv("QWEN_API_KEY", cls.dashscope_api_key),
            dashscope_model=os.getenv("DASHSCOPE_MODEL", cls.dashscope_model),
            temperature=float(os.getenv("VERILOG_TEMPERATURE", cls.temperature)),
            max_tokens=int(os.getenv("VERILOG_MAX_TOKENS", cls.max_tokens)),
            max_code_attempts=int(os.getenv("VM_MAX_CODE_ATTEMPTS", cls.max_code_attempts)),
            max_debug_iterations=int(os.getenv("VM_MAX_DEBUG_ITERATIONS", cls.max_debug_iterations)),
            output_dir=os.getenv("VM_OUTPUT_DIR", cls.output_dir),
            log_level=os.getenv("VM_LOG_LEVEL", cls.log_level),
        )

    def to_dict(self) -> dict:
        """Convert configuration to dictionary."""
        return {
            "backend": self.backend,
            "cloud_provider": self.cloud_provider,
            "model": self.model,
            "ollama_base_url": self.ollama_base_url,
            "ollama_model": self.ollama_model,
            "ollama_timeout": self.ollama_timeout,
            "debug_model": self.debug_model,
            "dashscope_model": self.dashscope_model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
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
