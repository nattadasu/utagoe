"""Rich/JSON reporting for lint results."""

from __future__ import annotations

from pathlib import Path

from rich import box
from rich.console import Console
from rich.table import Table

from utagoe.lint.codes import CODES
from utagoe.lint.linter import LintIssue


def _escape(text: str) -> str:
    """Escape Rich markup brackets so lyric text prints literally."""
    return text.replace("[", "\\[").replace("]", "\\]")


def build_json(
    checked: list[Path],
    results: dict[str, tuple[list[LintIssue], list[LintIssue]]],
) -> dict[str, object]:
    """Build the machine-readable lint payload."""
    files: list[dict[str, object]] = []
    total_errors = 0
    total_warnings = 0
    for path in checked:
        key = str(path)
        if key not in results:
            continue
        errors, warnings = results[key]
        if not errors and not warnings:
            continue
        total_errors += len(errors)
        total_warnings += len(warnings)
        files.append(
            {
                "path": key,
                "errors": [e.to_dict() for e in errors],
                "warnings": [w.to_dict() for w in warnings],
            }
        )
    return {
        "summary": {
            "files_checked": len(checked),
            "files_with_issues": len(files),
            "total_errors": total_errors,
            "total_warnings": total_warnings,
        },
        "files": files,
    }


def print_human(
    ordered: list[tuple[Path, list[LintIssue], list[LintIssue]]],
    total_files: int,
    disabled: set[str],
) -> tuple[int, int]:
    """Print Rich grouped output; return ``(errors, warnings)`` totals."""
    console = Console()
    total_errors = 0
    total_warnings = 0
    console.print(f"[cyan]Linting {total_files} ASS file(s)...[/cyan]")
    if disabled:
        console.print(f"[dim]Disabled rules: {', '.join(sorted(disabled))}[/dim]\n")
    for path, errors, warnings in ordered:
        if not errors and not warnings:
            continue
        total_errors += len(errors)
        total_warnings += len(warnings)
        console.print(f"\n[bold cyan]📄 {path}[/bold cyan]\n")
        by_line: dict[int, list[LintIssue]] = {}
        for issue in [*errors, *warnings]:
            by_line.setdefault(issue.line, []).append(issue)
        for line_num in sorted(by_line):
            issues_at_line = by_line[line_num]
            time_str = ""
            if issues_at_line and (st := issues_at_line[0].start_time) is not None:
                h, rem = divmod(st, 3600)
                m, s = divmod(rem, 60)
                if h:
                    time_str = f" @ {int(h):02d}:{int(m):02d}:{s:05.2f}"
                else:
                    time_str = f" @ {int(m):02d}:{s:05.2f}"
            console.print(f"Line [bold cyan]{line_num}[/bold cyan]{time_str}")
            for issue in by_line[line_num]:
                color = "red" if issue.level == "error" else "yellow"
                symbol = "✗" if issue.level == "error" else "⚠"
                full = _escape(issue.full_line)
                if issue.context and issue.context in issue.full_line:
                    idx = issue.full_line.find(issue.context)
                    before = _escape(issue.full_line[:idx])
                    mid = _escape(issue.context)
                    after = _escape(issue.full_line[idx + len(issue.context) :])
                    console.print(
                        f"  [{color}]{symbol} {issue.code}[/{color}]: "
                        f"{before}[bold {color}]{mid}[/bold {color}]{after}",
                        highlight=False,
                    )
                else:
                    console.print(
                        f"  [{color}]{symbol} {issue.code}[/{color}]: {full}",
                        highlight=False,
                    )
                if issue.message:
                    console.print(
                        f"         [dim]> {issue.message}[/dim]", highlight=False
                    )
    console.print()
    table = Table(
        title="[bold cyan]Linting Summary[/bold cyan]",
        show_header=False,
        box=box.ROUNDED,
        padding=(0, 1),
        expand=False,
    )
    table.add_column("Metric", style="cyan", no_wrap=True)
    table.add_column("Count", justify="right", no_wrap=True)
    table.add_row("Files checked", str(total_files))
    table.add_row("Files with issues", str(len(ordered)))
    table.add_row(
        "Errors",
        f"[red bold]{total_errors}[/red bold]" if total_errors else "[green]0[/green]",
    )
    table.add_row(
        "Warnings",
        f"[yellow]{total_warnings}[/yellow]" if total_warnings else "[green]0[/green]",
    )
    console.print(table)
    if total_errors > 0:
        console.print("\n[red bold]❌ Linting failed with errors[/red bold]")
    elif total_warnings > 0:
        console.print("\n[yellow]⚠️  Linting passed with warnings[/yellow]")
    else:
        console.print("\n[green bold]✅ All files passed linting![/green bold]")
    return total_errors, total_warnings


def print_codes() -> None:
    """Print the UGL- code reference table."""
    console = Console()
    table = Table(
        title="Lint Error Codes",
        box=box.ROUNDED,
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Code", style="cyan", width=9)
    table.add_column("Category", style="blue", width=24)
    table.add_column("Level", width=8)
    table.add_column("Message", style="white")
    sorted_codes = sorted(CODES.keys())
    for i, code in enumerate(sorted_codes):
        rule = CODES[code]
        color = "red" if rule.level == "error" else "yellow"
        add_section = i + 1 < len(sorted_codes) and (
            CODES[sorted_codes[i + 1]].category != rule.category
        )
        table.add_row(
            code,
            rule.category,
            f"[{color}]{rule.level.upper()}[/{color}]",
            rule.message,
            end_section=add_section,
        )
    console.print(table)
