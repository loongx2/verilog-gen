"""
VerilogMaker CLI - Command-line interface for Verilog code generation.

Usage:
    verilog-make "Create a 16-depth FIFO with 8-bit data width"
    verilog-make --file specification.txt
    verilog-make --check
"""

import logging
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from verilog_maker.config.settings import Config, default_config
from verilog_maker.framework import VerilogMaker, GenerationResult, PipelineStage

console = Console()


def setup_logging(log_level: str = "INFO", log_file: str = "verilog_maker.log"):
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
@click.option("--model", "-m", default=None, help="Ollama model to use")
@click.option("--output-dir", "-o", default=None, help="Output directory")
@click.option("--max-plans", default=None, type=int, help="Number of plans to generate")
@click.option("--max-attempts", default=None, type=int, help="Maximum code generation attempts")
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose output")
def generate(
    specification: str,
    spec_file: str,
    model: str,
    output_dir: str,
    max_plans: int,
    max_attempts: int,
    verbose: bool
):
    """
    Generate Verilog code from a specification.
    
    SPECIFICATION is a natural language description of the hardware module.
    Example: verilog-make "Create a 4-bit up counter with enable"
    """
    # Get specification
    if not specification and not spec_file:
        console.print("[red]Error: Provide a specification or use --file[/red]")
        return
    
    if spec_file:
        specification = Path(spec_file).read_text().strip()
    
    # Configure
    config = Config.from_env()
    if model:
        config.model = model
    if output_dir:
        config.output_dir = output_dir
    if max_plans:
        config.max_plans = max_plans
    if max_attempts:
        config.max_code_attempts = max_attempts
    
    setup_logging(
        log_level="DEBUG" if verbose else config.log_level,
        log_file=config.log_file
    )
    
    # Display specification
    console.print(Panel(
        f"[cyan]{specification}[/cyan]",
        title="Specification",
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
            ollama_base_url=config.ollama_base_url,
            model=config.model,
            output_dir=config.output_dir,
            persist_kb=config.kb_persist,
            kb_dir=config.kb_dir,
            max_plans=config.max_plans,
            max_code_attempts=config.max_code_attempts,
            max_debug_iterations=config.max_debug_iterations,
            temperature=config.temperature
        )
        
        progress.update(task, description="Checking Ollama connection...")
        
        if not vm.check_ollama_connection():
            console.print("[red]Error: Cannot connect to Ollama server[/red]")
            console.print("Make sure Ollama is running: ollama serve")
            console.print(f"Pull the model: [yellow]ollama pull {config.model}[/yellow]")
            return
        
        progress.update(task, description="Generating Verilog code...")
        
        # Generate code
        result = vm.generate(specification)
    
    # Display results
    _display_result(result, verbose)


@cli.command()
@click.option("--model", "-m", default=None, help="Model to check")
def check(model: str):
    """Check if Ollama and the model are available."""
    config = Config.from_env()
    model_to_check = model or config.model
    
    console.print(f"Checking Ollama connection to {config.ollama_base_url}...")
    
    try:
        vm = VerilogMaker(
            ollama_base_url=config.ollama_base_url,
            model=model_to_check
        )
        
        if vm.check_ollama_connection():
            console.print(f"[green]✓[/green] Connected to Ollama")
            console.print(f"[green]✓[/green] Model '{model_to_check}' is available")
            
            models = vm.llm_client.list_models()
            console.print(f"\nAvailable models:")
            for m in models:
                console.print(f"  - {m}")
        else:
            console.print(f"[red]✗[/red] Cannot connect to Ollama")
            console.print("Make sure Ollama is running: ollama serve")
            
    except Exception as e:
        console.print(f"[red]✗[/red] Error: {e}")


@cli.command()
def list_tools():
    """List available tools in the framework."""
    from verilog_maker.agent.react_engine import ToolRegistry
    from verilog_maker.tools.verilog_tools import (
        VerilogSyntaxChecker, VerilogSimulator,
        ASTWaveformTracer, VerilogKnowledgeRetriever
    )
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    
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
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    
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
