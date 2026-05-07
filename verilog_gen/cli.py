"""
VerilogMaker CLI - Command-line interface for Verilog code generation.

Usage:
    verilog-gen "Create a 16-depth FIFO with 8-bit data width"
    verilog-gen --file specification.txt
    verilog-gen check
"""

import logging
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from verilog_gen.config.settings import Config, default_config
from verilog_gen.framework import VerilogMaker, GenerationResult, SimulationResult, PipelineStage

console = Console()


def setup_logging(log_level: str = "INFO", log_file: str = "verilog_gen.log"):
    """Configure logging."""
    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler(sys.stderr)
        ]
    )


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """VerilogMaker - AI-powered Verilog code generation using ReAct agents."""
    pass


@cli.command()
@click.argument("specification", required=False)
@click.option("--file", "-f", "spec_file", type=click.Path(exists=True),
              help="Read specification from file")
@click.option("--model", "-m", default=None,
              help="Primary model name (gemini default: gemini-2.5-flash; ollama default: qwen3.5:9b)")
@click.option("--backend", "-b", default=None,
              type=click.Choice(["gemini", "ollama", "hybrid", "qwen"], case_sensitive=False),
              help="LLM backend: gemini, ollama, hybrid, or qwen (all-online DashScope)")
@click.option("--cloud", default=None,
              type=click.Choice(["gemini", "qwen3-coder-flash"], case_sensitive=False),
              help="Cloud provider for repair/debug/TB agents (default: gemini)")
@click.option("--ollama-model", default=None,
              type=click.Choice(["qwen3.5:9b", "gemma4:e4b"], case_sensitive=False),
              help="Ollama model for local/hybrid generation (default: qwen3.5:9b)")
@click.option("--debug-model", default=None,
              help="Gemini model for hybrid debug/reflexion (default: gemini-2.5-flash)")
@click.option("--ollama-timeout", default=None, type=int,
              help="Seconds to wait for each Ollama request (default: 600)")
@click.option("--output-dir", "-o", default=None, help="Output directory")
@click.option("--max-attempts", default=None, type=int, help="Maximum code generation attempts")
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose output")
def generate(
    specification: str,
    spec_file: str,
    model: str,
    backend: str,
    cloud: str,
    ollama_model: str,
    debug_model: str,
    ollama_timeout: int,
    output_dir: str,
    max_attempts: int,
    verbose: bool
):
    """
    Generate Verilog code from a specification.

    SPECIFICATION is a natural language description of the hardware module.
    Example: verilog-gen "Create a 4-bit up counter with enable"
    """
    # Get specification
    if not specification and not spec_file:
        console.print("[red]Error: Provide a specification or use --file[/red]")
        return

    if spec_file:
        specification = Path(spec_file).read_text().strip()

    # Configure
    config = Config.from_env()
    if backend:
        config.backend = backend
    if cloud:
        config.cloud_provider = cloud
    elif backend == "qwen":
        config.cloud_provider = "qwen3-coder-flash"
    if model:
        config.model = model
    elif config.backend == "ollama" and not model:
        config.model = "qwen3.5:9b"
    if ollama_model:
        config.ollama_model = ollama_model
    if debug_model:
        config.debug_model = debug_model
    if ollama_timeout is not None:
        config.ollama_timeout = ollama_timeout
    if output_dir:
        config.output_dir = output_dir
    if max_attempts:
        config.max_code_attempts = max_attempts

    setup_logging(
        log_level="DEBUG" if verbose else config.log_level,
        log_file=config.log_file
    )

    # Display specification
    if config.backend == "hybrid":
        title = (
            f"Specification (hybrid: ollama/{config.ollama_model} "
            f"→ {config.cloud_provider}/{config.debug_model if config.cloud_provider == 'gemini' else config.dashscope_model})"
        )
    else:
        title = f"Specification (backend: {config.backend}, cloud: {config.cloud_provider}, model: {config.model})"
    console.print(Panel(
        f"[cyan]{specification}[/cyan]",
        title=title,
        border_style="blue"
    ))

    # Initialize framework
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console
    ) as progress:

        task = progress.add_task("Initializing VerilogMaker...", total=None)

        vm = VerilogMaker(
            model=config.model,
            backend=config.backend,
            cloud_provider=config.cloud_provider,
            ollama_base_url=config.ollama_base_url,
            ollama_model=config.ollama_model,
            ollama_timeout=config.ollama_timeout,
            debug_model=config.debug_model,
            dashscope_model=config.dashscope_model,
            output_dir=config.output_dir,
            persist_kb=config.kb_persist,
            kb_dir=config.kb_dir,
            max_code_attempts=config.max_code_attempts,
            max_debug_iterations=config.max_debug_iterations,
            temperature=config.temperature
        )

        if config.backend == "hybrid":
            _cloud_model = config.dashscope_model if config.cloud_provider == "qwen3-coder-flash" else config.debug_model
            backend_label = f"Ollama/{config.ollama_model} + {config.cloud_provider}/{_cloud_model}"
        elif config.backend == "ollama":
            backend_label = f"Ollama ({config.ollama_base_url})"
        else:
            _cloud_model = config.dashscope_model if config.cloud_provider == "qwen3-coder-flash" else config.model
            backend_label = f"{config.cloud_provider} API ({_cloud_model})"
        progress.update(task, description=f"Checking {backend_label} connection...")

        if not vm.check_connection():
            console.print(f"[red]Error: Cannot connect to {backend_label}[/red]")
            if config.backend in ("ollama", "hybrid"):
                console.print("Make sure Ollama is running: ollama serve")
            if config.cloud_provider == "gemini":
                console.print("Make sure GOOGLE_API_KEY is set correctly.")
            if config.cloud_provider == "qwen3-coder-flash":
                console.print("Make sure QWEN_API_KEY is set correctly.")
            return

        progress.update(task, description="Generating Verilog code...")

        # Generate code
        result = vm.generate(specification)

    # Display results
    _display_result(result, verbose)


@cli.command()
@click.option("--model", "-m", default=None, help="Model to check")
@click.option("--backend", "-b", default=None,
              type=click.Choice(["gemini", "ollama", "hybrid", "qwen"], case_sensitive=False),
              help="LLM backend to check (gemini, ollama, hybrid, or qwen)")
@click.option("--cloud", default=None,
              type=click.Choice(["gemini", "qwen3-coder-flash"], case_sensitive=False),
              help="Cloud provider to check (gemini or qwen3-coder-flash)")
def check(model: str, backend: str, cloud: str):
    """Check if the configured LLM backend and model are available."""
    config = Config.from_env()
    if backend:
        config.backend = backend
    if cloud:
        config.cloud_provider = cloud
    elif backend == "qwen":
        config.cloud_provider = "qwen3-coder-flash"

    _cloud_model = config.dashscope_model if config.cloud_provider == "qwen3-coder-flash" else config.debug_model

    # Resolve the model to display/check: prefer explicit --model, then the
    # cloud-provider-specific model, then the generic config.model.
    if model:
        model_to_check = model
    elif config.backend == "ollama":
        model_to_check = config.ollama_model
    elif config.cloud_provider == "qwen3-coder-flash":
        model_to_check = config.dashscope_model
    else:
        model_to_check = config.debug_model or config.model
    if config.backend == "hybrid":
        backend_label = f"Hybrid (Ollama/{config.ollama_model} + {config.cloud_provider}/{_cloud_model})"
    elif config.backend == "ollama":
        backend_label = f"Ollama ({config.ollama_base_url})"
    else:
        # If --cloud was given without --backend, backend is 'gemini' by default but
        # the actual cloud provider may be qwen3-coder-flash — show that instead.
        backend_label = f"{config.cloud_provider} API ({_cloud_model})"
    console.print(f"Checking {backend_label} connection...")

    try:
        vm = VerilogMaker(
            model=model_to_check,
            backend=config.backend,
            cloud_provider=config.cloud_provider,
            ollama_base_url=config.ollama_base_url,
            ollama_model=config.ollama_model,
            debug_model=config.debug_model,
            dashscope_model=config.dashscope_model,
        )

        if vm.check_connection():
            console.print(f"[green]✓[/green] Connected to {backend_label}")
            console.print(f"[green]✓[/green] Model '{model_to_check}' ready")

            models = vm.llm_client.list_models() if hasattr(vm.llm_client, "list_models") else []
            if models:
                console.print(f"\nAvailable models:")
                for m in models:
                    console.print(f"  - {m}")
        else:
            console.print(f"[red]✗[/red] Cannot connect to {backend_label}")
            if config.backend in ("ollama", "hybrid"):
                console.print("Make sure Ollama is running: ollama serve")
            if config.cloud_provider == "gemini":
                console.print("Make sure GOOGLE_API_KEY is set correctly.")
            if config.cloud_provider == "qwen3-coder-flash":
                console.print("Make sure QWEN_API_KEY is set correctly.")

    except Exception as e:
        console.print(f"[red]✗[/red] Error: {e}")


@cli.command()
@click.argument("verilog_file", type=click.Path(exists=True))
@click.option("--tb", "testbench_file", default=None, type=click.Path(exists=True),
              help="Path to an existing testbench file")
@click.option("--spec", "specification", default="",
              help="Natural-language specification used when auto-generating a testbench")
@click.option("--backend", "-b", default=None,
              type=click.Choice(["gemini", "ollama", "hybrid", "qwen"], case_sensitive=False),
              help="LLM backend: gemini, ollama, hybrid, or qwen (all-online DashScope)")
@click.option("--cloud", default=None,
              type=click.Choice(["gemini", "qwen3-coder-flash"], case_sensitive=False),
              help="Cloud provider for repair/debug/TB agents (gemini or qwen3-coder-flash)")
@click.option("--model", "-m", default=None, help="Model name override")
@click.option("--output-dir", "-o", default=None, help="Output directory")
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose output")
def simulate(
    verilog_file: str,
    testbench_file: str,
    specification: str,
    backend: str,
    cloud: str,
    model: str,
    output_dir: str,
    verbose: bool,
):
    """
    Simulate a Verilog DUT, auto-generating a testbench if none is provided.

    VERILOG_FILE is the path to the Verilog DUT source file.
    Example: verilog-gen simulate counter.v --spec "4-bit up counter"
    """
    config = Config.from_env()
    if backend:
        config.backend = backend
    if cloud:
        config.cloud_provider = cloud
    elif backend == "qwen":
        config.cloud_provider = "qwen3-coder-flash"
    if model:
        config.model = model
    elif config.backend == "ollama" and not model:
        config.model = "qwen3.5:9b"
    if output_dir:
        config.output_dir = output_dir

    setup_logging(
        log_level="DEBUG" if verbose else config.log_level,
        log_file=config.log_file,
    )

    console.print(Panel(
        f"[cyan]{Path(verilog_file).resolve()}[/cyan]",
        title="Simulating Verilog DUT",
        border_style="blue",
    ))

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("Initializing VerilogMaker...", total=None)

        vm = VerilogMaker(
            model=config.model,
            backend=config.backend,
            cloud_provider=config.cloud_provider,
            ollama_base_url=config.ollama_base_url,
            ollama_model=config.ollama_model,
            ollama_timeout=config.ollama_timeout,
            debug_model=config.debug_model,
            dashscope_model=config.dashscope_model,
            output_dir=config.output_dir,
            persist_kb=config.kb_persist,
            kb_dir=config.kb_dir,
            max_code_attempts=config.max_code_attempts,
            max_debug_iterations=config.max_debug_iterations,
            temperature=config.temperature,
        )

        progress.update(task, description="Running simulation...")

        result = vm.simulate(
            verilog_file=verilog_file,
            testbench_file=testbench_file,
            specification=specification,
        )

    _display_simulation_result(result, verbose)


@cli.command()
def list_tools():
    """List available tools in the framework."""
    from verilog_gen.agent.react_engine import ToolRegistry
    from verilog_gen.tools.verilog_tools import (
        VerilogSyntaxChecker, VerilogSimulator,
        ASTWaveformTracer, VerilogKnowledgeRetriever
    )
    from verilog_gen.vector_db.knowledge_base import VerilogKnowledgeBase
    
    config = Config.from_env()
    kb = VerilogKnowledgeBase()
    
    registry = ToolRegistry()
    registry.register("check_syntax", VerilogSyntaxChecker())
    registry.register("simulate", VerilogSimulator())
    registry.register("debug", ASTWaveformTracer())
    registry.register("retrieve_knowledge", VerilogKnowledgeRetriever(kb))
    
    table = Table(title="Available Tools")
    table.add_column("Tool Name", style="cyan")
    table.add_column("Available", style="green")
    table.add_column("Description")
    
    tools_info = {
        "check_syntax": "Check Verilog syntax using iverilog/verilator",
        "simulate": "Simulate Verilog with testbenches",
        "debug": "AST-based waveform tracing for debugging",
        "retrieve_knowledge": "Search Verilog knowledge base"
    }
    
    for tool_name in registry.list_tools():
        tool = registry.get(tool_name)
        available = getattr(tool, "available", "N/A")
        table.add_row(
            tool_name,
            str(available),
            tools_info.get(tool_name, "")
        )
    
    console.print(table)


@cli.command()
def knowledge_stats():
    """Show knowledge base statistics."""
    from verilog_gen.vector_db.knowledge_base import VerilogKnowledgeBase
    
    config = Config.from_env()
    kb = VerilogKnowledgeBase()
    kb.load_default_knowledge()
    
    console.print(Panel(
        f"Knowledge Base Size: [bold]{kb.size}[/bold] documents\n"
        f"Embedding Model: {kb.embedding_model_name}\n"
        f"Vector Dimension: {kb.dimension}",
        title="Knowledge Base Statistics",
        border_style="green"
    ))


def _display_simulation_result(result: SimulationResult, verbose: bool = False):
    """Display simulation result to console."""
    if result.passed:
        console.print(Panel(
            "[green]All assertions passed[/green]",
            title="[green]✓ PASS[/green]",
            border_style="green",
        ))
    else:
        body_lines = []
        if result.compile_errors:
            body_lines.append(
                f"[red]Compile errors:[/red]\n{result.compile_errors[:500]}"
            )
        if result.assertion_failures:
            body_lines.append("[red]Assertion failures:[/red]")
            for af in result.assertion_failures[:10]:
                body_lines.append(f"  • {af}")
        if not body_lines and result.error_messages:
            for msg in result.error_messages[:3]:
                body_lines.append(msg[:300])
        console.print(Panel(
            "\n".join(body_lines) if body_lines else "(no details)",
            title="[red]✗ FAIL[/red]",
            border_style="red",
        ))

    console.print(f"  Iterations:  {result.iterations}")
    if result.vcd_file:
        console.print(f"  VCD file:    [bold]{result.vcd_file}[/bold]")

    if verbose:
        console.print("\n[bold]Simulation Metadata:[/bold]")
        for key, value in result.to_dict().items():
            console.print(f"  {key}: {value}")


def _display_result(result: GenerationResult, verbose: bool = False):
    """Display generation result to console."""
    if result.success:
        console.print("\n[green]✓ Verilog generation successful![/green]")
        
        # Show output file
        if result.output_file:
            console.print(f"Output file: [bold]{result.output_file}[/bold]")
        
        # Display code
        if result.verilog_code:
            console.print(Panel(
                result.verilog_code,
                title="Generated Verilog Code",
                border_style="green"
            ))
    else:
        console.print("\n[yellow]⚠ Verilog generation completed with issues[/yellow]")
        
        # Show errors
        if result.error_messages:
            console.print("\n[red]Errors:[/red]")
            for i, error in enumerate(result.error_messages[-5:], 1):
                console.print(f"  {i}. {error[:200]}")
        
        # Show partial code if available
        if result.verilog_code:
            console.print(Panel(
                result.verilog_code,
                title="Generated Code (needs fixes)",
                border_style="yellow"
            ))
    
    # Show metadata if verbose
    if verbose:
        console.print("\n[bold]Generation Metadata:[/bold]")
        for key, value in result.to_dict().items():
            console.print(f"  {key}: {value}")


def main():
    """Main entry point."""
    cli()


if __name__ == "__main__":
    main()
