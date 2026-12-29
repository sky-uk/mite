"""Convert a Playwright codegen script into a runnable ``mite_playwright`` journey.

The input is what ``playwright codegen --target python-async`` writes: an
``async def run(playwright)`` function plus the code that starts it. The
script is parsed and rewritten, never run, so converting needs no browser.

The rewrite is deliberately simple. ``run`` becomes a ``@mite_playwright``
journey that splits into one transaction per ``goto()``. The decorator
starts Playwright, so the startup code is dropped. The browser always runs
headless, ``page.pause()`` is removed, and the closing calls move into a
``finally`` so a failing journey doesn't leave browsers running under load.
Everything else is kept as recorded, values typed into fields included.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .har import HarConversionError

ASYNC_MODULE = "playwright.async_api"
SYNC_MODULE = "playwright.sync_api"
# Imports the generated file supplies itself, or that only the dropped
# startup code used
DROPPED_IMPORTS = {"asyncio", ASYNC_MODULE}


class ScriptConversionError(HarConversionError):
    """The script can't be converted. The message tells the user why."""


@dataclass
class ScriptConversion:
    """The result of a conversion."""

    steps: int
    notes: list[str] = field(default_factory=list)


def _is_call_to(node: ast.AST, attr: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == attr
    )


def _contains_call(stmt: ast.stmt, attr: str) -> bool:
    return any(_is_call_to(node, attr) for node in ast.walk(stmt))


def _awaited_call(stmt: ast.stmt) -> ast.Call | None:
    """The call in an ``await x.y(...)`` statement."""
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Await):
        call = stmt.value.value
        if isinstance(call, ast.Call):
            return call
    return None


def _is_close(stmt: ast.stmt, names: set[str]) -> bool:
    """``await context.close()`` or ``await browser.close()``."""
    call = _awaited_call(stmt)
    return (
        call is not None
        and _is_call_to(call, "close")
        and isinstance(call.func.value, ast.Name)  # type: ignore[attr-defined]
        and call.func.value.id in names  # type: ignore[attr-defined]
    )


def _find_run(tree: ast.Module, source: str) -> ast.AsyncFunctionDef:
    imports = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    if SYNC_MODULE in imports:
        raise ScriptConversionError(
            f"{source} uses the sync Playwright API; record it again with"
            " playwright codegen --target python-async"
        )
    if ASYNC_MODULE not in imports:
        raise ScriptConversionError(
            f"{source} is not a Playwright script: it doesn't import"
            f" {ASYNC_MODULE}"
        )
    # codegen's run() takes the Playwright object; a pytest test takes a page
    candidates = [
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
        and len(node.args.args) == 1
        and any(_is_call_to(n, "launch") for n in ast.walk(node))
    ]
    if len(candidates) != 1:
        raise ScriptConversionError(
            f"{source} doesn't look like playwright codegen --target"
            " python-async output: expected one async function that takes"
            f" playwright and launches a browser, found {len(candidates)}"
        )
    return candidates[0]


def _force_headless(stmts: list[ast.stmt], notes: list[str]) -> None:
    for stmt in stmts:
        for node in ast.walk(stmt):
            if _is_call_to(node, "launch"):
                before = len(node.keywords)  # type: ignore[attr-defined]
                node.keywords = [  # type: ignore[attr-defined]
                    k for k in node.keywords if k.arg != "headless"  # type: ignore[attr-defined]
                ]
                if len(node.keywords) != before:  # type: ignore[attr-defined]
                    notes.append("The browser runs headless; headless=False was removed.")


def _assigned_names(stmts: list[ast.stmt]) -> set[str]:
    return {
        target.id
        for stmt in stmts
        if isinstance(stmt, ast.Assign)
        for target in stmt.targets
        if isinstance(target, ast.Name)
    }


def _step_name(n: int, stmt: ast.stmt) -> str:
    for node in ast.walk(stmt):
        if _is_call_to(node, "goto") and node.args:  # type: ignore[attr-defined]
            url = node.args[0]  # type: ignore[attr-defined]
            if isinstance(url, ast.Constant) and isinstance(url.value, str):
                parts = urlsplit(url.value)
                # no query string, so repeated runs aggregate under one name
                return f"Step {n} | {parts.netloc}{parts.path or '/'}"
    return f"Step {n}"


def _wrap_step(n: int, stmts: list[ast.stmt]) -> ast.stmt:
    transaction = ast.AsyncWith(
        items=[
            ast.withitem(
                context_expr=ast.parse(
                    f"ctx.transaction({_step_name(n, stmts[0])!r})", mode="eval"
                ).body
            )
        ],
        body=stmts,
    )
    return ast.AsyncWith(
        items=[
            ast.withitem(
                context_expr=ast.parse(
                    "ensure_fixed_separation(SEPARATION_S)", mode="eval"
                ).body
            )
        ],
        body=[transaction],
    )


def _journey(run: ast.AsyncFunctionDef, notes: list[str]) -> tuple[ast.AsyncFunctionDef, int]:
    body = list(run.body)

    paused = [s for s in body if (c := _awaited_call(s)) and _is_call_to(c, "pause")]
    if paused:
        body = [s for s in body if s not in paused]
        notes.append("page.pause() was removed; it would stop the journey.")
    if any(_contains_call(s, "wait_for_timeout") for s in body):
        notes.append(
            "wait_for_timeout() calls are kept; they count towards the"
            " transaction times."
        )
    _force_headless(body, notes)

    first_goto = next(
        (i for i, s in enumerate(body) if _contains_call(s, "goto")), None
    )
    if first_goto is None:
        raise ScriptConversionError("the script never calls goto(); nothing to replay")
    setup, actions = body[:first_goto], body[first_goto:]

    setup_names = _assigned_names(setup)
    closes = [s for s in actions if _is_close(s, setup_names)]
    actions = [s for s in actions if s not in closes]
    if not closes:
        closes = [
            ast.parse(f"await {name}.close()").body[0]
            for stmt in setup
            if isinstance(stmt, ast.Assign) and _contains_call(stmt, "launch")
            for name in _assigned_names([stmt])
        ]

    steps: list[list[ast.stmt]] = []
    for stmt in actions:
        if not steps or _contains_call(stmt, "goto"):
            steps.append([])
        steps[-1].append(stmt)
    wrapped = [_wrap_step(n, stmts) for n, stmts in enumerate(steps, start=1)]

    main: list[ast.stmt] = (
        [ast.Try(body=wrapped, handlers=[], orelse=[], finalbody=closes)]
        if closes
        else wrapped
    )
    # Parsed from source so the node fits the running Python's ast
    journey = ast.parse(
        f"@mite_playwright\nasync def journey(ctx, {run.args.args[0].arg}):\n    pass"
    ).body[0]
    assert isinstance(journey, ast.AsyncFunctionDef)
    journey.body = setup + main
    return journey, len(steps)


def _kept_imports(tree: ast.Module) -> list[ast.stmt]:
    kept = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [a for a in node.names if a.name not in DROPPED_IMPORTS]
            if names:
                kept.append(ast.Import(names=names))
        elif isinstance(node, ast.ImportFrom) and node.module not in DROPPED_IMPORTS:
            kept.append(node)
    return kept


def _uses_name(node: ast.AST, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node))


def _header(source_name: str, notes: list[str]) -> str:
    lines = [
        f"Generated by `mite convert` from {source_name}.",
        "",
        "This file is a starting point to review and edit. Values typed into",
        "fields are kept as recorded: move credentials to config, for example",
        "ctx.config.get('password'), set with MITE_CONF_password, before you",
        "share or commit it.",
        "",
        "Each journey runs a real browser. Install it on every runner with",
        "`playwright install chromium`, and keep JOURNEYS low: every copy of the",
        "journey holds its own browser.",
    ]
    if notes:
        lines += ["", *notes]
    lines += [
        "",
        "Run the journey once:",
        "  mite journey <module>:journey --runs=1",
        "Run it under load (edit the settings below):",
        "  mite scenario <module>:scenario",
        "<module> is this file's name without .py; run from its directory.",
    ]
    return "".join(f"# {line}".rstrip() + "\n" for line in lines)


def playwright_convert_to_mite(
    script: str | Path, converted_file_name: str | Path
) -> ScriptConversion:
    """Convert a codegen script to a file with a ``mite_playwright`` journey.

    Raises:
        ScriptConversionError: the script isn't async codegen output, or the
            destination exists.
    """
    path = Path(script)
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        raise ScriptConversionError(
            f"{path} is not valid Python: {error.msg} (line {error.lineno})"
        ) from None
    run = _find_run(tree, str(path))
    notes: list[str] = []
    journey, steps = _journey(run, notes)

    mite_imports = [
        "from mite import ensure_fixed_separation",
        "from mite.volume_model import Constant",
        "from mite_playwright import expect, mite_playwright"
        if _uses_name(journey, "expect")
        else "from mite_playwright import mite_playwright",
    ]
    kept = _kept_imports(tree)
    import_code = "\n".join(
        ([ast.unparse(ast.Module(body=kept, type_ignores=[])), ""] if kept else [])
        + mite_imports
    )
    journey_code = ast.unparse(ast.fix_missing_locations(journey))
    text = (
        _header(path.name, notes)
        + "\n"
        + import_code
        + "\n\n\n"
        "# Load settings: edit these to change the test.\n"
        "SEPARATION_S = 1  # minimum seconds each step takes\n"
        "DURATION_S = 300\n"
        "# Copies of the journey running at once; each copy repeats the journey\n"
        "# until DURATION_S ends, and runs its own browser.\n"
        "JOURNEYS = 1\n"
        "\n\n"
        + journey_code
        + "\n\n\n"
        "def scenario():\n"
        "    return [\n"
        '        [f"{__name__}:journey", None, Constant(duration=DURATION_S, tps=JOURNEYS)],\n'
        "    ]\n"
    )
    try:
        with open(converted_file_name, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        raise ScriptConversionError(
            f"{converted_file_name} already exists; refusing to overwrite"
        ) from None
    return ScriptConversion(steps=steps, notes=notes)
