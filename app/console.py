"""Small console helpers for the command-line interface."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Sequence


def format_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f") if value == value.to_integral() else format(value, "f")
    return str(value)


def print_table(rows: Iterable[dict], columns: Sequence[str], headers: Sequence[str] | None = None, *, empty_message: str = "(no rows)") -> None:
    rows = list(rows)
    if not rows:
        print("  " + empty_message)
        return
    titles = list(headers) if headers else list(columns)
    table = [[format_value(row.get(col)) for col in columns] for row in rows]
    widths = [max(len(titles[i]), *(len(line[i]) for line in table)) for i in range(len(columns))]
    print("  " + "  ".join(titles[i].ljust(widths[i]) for i in range(len(columns))))
    print("  " + "  ".join("-" * widths[i] for i in range(len(columns))))
    for line in table:
        print("  " + "  ".join(line[i].ljust(widths[i]) for i in range(len(columns))))


def prompt(text: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    while True:
        try:
            raw = input(f"{text}{suffix}: ").strip()
        except EOFError:
            print()
            return default if default is not None else ""
        if raw:
            return raw
        if default is not None:
            return str(default)
        print("  Please enter a value.")


def prompt_choice(text: str, allowed: Sequence[str], default: str | None = None) -> str:
    while True:
        value = prompt(text, default)
        if value in allowed:
            return value
        print(f"  Choose one of: {', '.join(allowed)}")
