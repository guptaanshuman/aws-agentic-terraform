"""CLI entry point for the AWS IaC Terraform Agent."""

from __future__ import annotations

import argparse
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from aws_iac_agent.agent import AwsIacAgent

console = Console()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="aws-iac-agent",
        description="Senior AWS Cloud & IaC Engineer agent grounded in terraform-aws-modules.",
    )
    parser.add_argument(
        "-p",
        "--prompt",
        help="Run a single prompt and exit instead of starting interactive mode.",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        help="Optional directory where the agent should write generated .tf files.",
    )
    parser.add_argument(
        "-m",
        "--model",
        help="Model name in LiteLLM format (e.g., gemini/gemini-3.5-flash-lite, openai/gpt-4o, anthropic/claude-sonnet-4-20250514, ollama/qwen2.5-coder:14b).",
    )
    return parser.parse_args(argv)


def _run_interactive(agent: AwsIacAgent, output_dir: str | None) -> int:
    console.print(
        Panel.fit(
            "[bold cyan]AWS IaC Terraform Agent[/bold cyan]\n"
            f"Model: [green]{agent.model}[/green] | Grounded in [yellow]terraform-aws-modules[/yellow]\n"
            "Commands: [bold]/reset[/bold] (new session), [bold]/exit[/bold] (quit)",
            border_style="cyan",
        )
    )

    while True:
        try:
            user_input = console.input("\n[bold green]You>[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Goodbye.[/dim]")
            return 0

        if not user_input:
            continue
        if user_input.lower() in {"/exit", "/quit", "exit", "quit"}:
            console.print("[dim]Goodbye.[/dim]")
            return 0
        if user_input.lower() == "/reset":
            agent.reset()
            console.print("[yellow]Conversation reset.[/yellow]")
            continue

        with console.status("[cyan]Verifying terraform-aws-modules & generating HCL...[/cyan]"):
            reply = agent.ask(user_input, output_dir=output_dir)

        console.print("\n[bold cyan]Agent>[/bold cyan]")
        console.print(Markdown(reply))


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)

    try:
        agent = AwsIacAgent(model=args.model)
    except ValueError as exc:
        console.print(f"[bold red]Configuration error:[/bold red] {exc}")
        return 1

    if args.prompt:
        with console.status("[cyan]Verifying terraform-aws-modules & generating HCL...[/cyan]"):
            reply = agent.ask(args.prompt, output_dir=args.output_dir)
        console.print(Markdown(reply))
        return 0

    return _run_interactive(agent, output_dir=args.output_dir)


if __name__ == "__main__":
    sys.exit(main())
