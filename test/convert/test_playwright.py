"""Tests for ``mite_convert.playwright``.

The script is converted without running it. Most tests run the generated
journey against a stand-in for Playwright, so they need no browser. One test,
marked ``playwright``, runs a converted script in a real Chromium.
"""

import ast
import http.server
import importlib.util
import itertools
import sys
import textwrap
import threading
import types
from pathlib import Path

import pytest

from mite.context import Context
from mite_convert.playwright import ScriptConversionError, playwright_convert_to_mite

HERE = Path(__file__).parent
SAMPLE = HERE / "codegen_sample.py"
GOLDEN = HERE / "codegen_journey.py"

_module_numbers = itertools.count()

CODEGEN = """\
import asyncio
from playwright.async_api import Playwright, async_playwright, expect


async def run(playwright: Playwright) -> None:
    browser = await playwright.chromium.launch(headless=False)
    context = await browser.new_context()
    page = await context.new_page()
{body}

async def main() -> None:
    async with async_playwright() as playwright:
        await run(playwright)


asyncio.run(main())
"""


def _script(tmp_path, body, template=CODEGEN):
    path = tmp_path / "codegen.py"
    path.write_text(template.format(body=textwrap.indent(textwrap.dedent(body), "    ")))
    return path


def _convert(tmp_path, script):
    out = tmp_path / "journey.py"
    return playwright_convert_to_mite(script, out), out


class _Fake:
    """Stands in for any Playwright object: every call and await is logged
    and gives another fake, so codegen's chains run."""

    def __init__(self, log, name="playwright"):
        self._log, self._name = log, name

    def __getattr__(self, attr):
        return _Fake(self._log, f"{self._name}.{attr}")

    def __call__(self, *args, **kwargs):
        self._log.append(self._name)
        if self._name.endswith(".click") and "(boom)" in self._name:
            raise RuntimeError("boom")
        called = "(boom)" if "boom" in repr((args, kwargs)) else "()"
        return _Fake(self._log, f"{self._name}{called}")

    def __await__(self):
        return self._resolve().__await__()

    async def _resolve(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _import_with_fake_playwright(path, log, monkeypatch):
    fake = types.ModuleType("mite_playwright")

    def mite_playwright(func):
        async def journey(ctx):
            return await func(ctx, _Fake(log))

        return journey

    fake.mite_playwright = mite_playwright
    fake.expect = lambda actual: _Fake(log, "expect")
    monkeypatch.setitem(sys.modules, "mite_playwright", fake)
    spec = importlib.util.spec_from_file_location(
        f"generated_script_{next(_module_numbers)}", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.SEPARATION_S = 0
    return module


def _transactions(messages):
    return [m["transaction"] for m in messages if m["type"] == "txn"]


# -- the generated file ------------------------------------------------------


def test_sample_matches_expected_journey(tmp_path):
    """test/convert/codegen_journey.py is the reference output for
    codegen_sample.py. Regenerate it if the output changes on purpose, and
    review the diff by hand."""
    _, out = _convert(tmp_path, SAMPLE)

    assert out.read_text() == GOLDEN.read_text()


def test_sample_drops_the_startup_code_and_runs_headless(tmp_path):
    conversion, out = _convert(tmp_path, SAMPLE)

    source = out.read_text()
    ast.parse(source)
    for gone in ["asyncio", "async_playwright", "headless", "page.pause", "def run"]:
        assert gone not in source.split("\n\n", 1)[1]
    assert "from playwright" not in source
    assert "from mite_playwright import expect, mite_playwright" in source
    assert "import re\n" in source  # the script's own imports stay
    assert conversion.steps == 2
    assert len(conversion.notes) == 2


async def test_one_transaction_per_goto(tmp_path, monkeypatch):
    script = _script(
        tmp_path,
        """\
        await page.goto("https://shop.example/a?x=1")
        await page.get_by_role("link", name="b").click()
        await page.goto("https://shop.example/b")
        await page.get_by_text("c").click()
        await context.close()
        await browser.close()
        """,
    )
    _, out = _convert(tmp_path, script)
    log, messages = [], []
    module = _import_with_fake_playwright(out, log, monkeypatch)

    await module.journey(Context(messages.append, {}))

    assert _transactions(messages) == [
        "Step 1 | shop.example/a",
        "Step 2 | shop.example/b",
    ]
    assert log[-2:] == [
        "playwright.chromium.launch().new_context().close",
        "playwright.chromium.launch().close",
    ]


async def test_browser_closes_when_a_step_fails(tmp_path, monkeypatch):
    script = _script(
        tmp_path,
        """\
        await page.goto("https://shop.example/")
        await page.get_by_role("link", name="boom").click()
        await context.close()
        await browser.close()
        """,
    )
    _, out = _convert(tmp_path, script)
    log = []
    module = _import_with_fake_playwright(out, log, monkeypatch)

    with pytest.raises(RuntimeError, match="boom"):
        await module.journey(Context(lambda m: None, {}))

    assert log[-1] == "playwright.chromium.launch().close"


def test_missing_close_calls_are_added(tmp_path):
    script = _script(tmp_path, 'await page.goto("https://shop.example/")\n')

    _, out = _convert(tmp_path, script)

    assert "    finally:\n        await browser.close()\n" in out.read_text()


def test_no_expect_import_when_unused(tmp_path):
    script = _script(tmp_path, 'await page.goto("https://shop.example/")\n')

    _, out = _convert(tmp_path, script)

    assert "from mite_playwright import mite_playwright\n" in out.read_text()


# -- rejected scripts --------------------------------------------------------


@pytest.mark.parametrize(
    "source,message",
    [
        (
            "from playwright.sync_api import sync_playwright\n",
            "uses the sync Playwright API; record it again with playwright"
            " codegen --target python-async",
        ),
        ("print('hello')\n", "is not a Playwright script"),
        (
            "from playwright.async_api import Page\n\n"
            "async def test_x(page: Page):\n    await page.goto('https://x.test')\n",
            "doesn't look like playwright codegen --target python-async output",
        ),
        ("def broken(:\n", "is not valid Python: "),
    ],
)
def test_unsupported_scripts_are_rejected(tmp_path, source, message):
    script = tmp_path / "codegen.py"
    script.write_text(source)

    with pytest.raises(ScriptConversionError, match=message):
        _convert(tmp_path, script)

    assert not (tmp_path / "journey.py").exists()


def test_script_without_goto_is_rejected(tmp_path):
    script = _script(tmp_path, "await context.close()\n")

    with pytest.raises(ScriptConversionError, match="never calls goto"):
        _convert(tmp_path, script)


def test_destination_is_never_overwritten(tmp_path):
    out = tmp_path / "journey.py"
    out.write_text("mine\n")

    with pytest.raises(ScriptConversionError, match="already exists"):
        playwright_convert_to_mite(SAMPLE, out)

    assert out.read_text() == "mine\n"


# -- in a real browser -------------------------------------------------------


class _Site(http.server.BaseHTTPRequestHandler):
    PAGES = {
        "/": b"<html><body><h1>Home</h1><a href='/form'>Sign in</a></body></html>",
        "/form": b"<html><body><form action='/done'><label>Email <input name=e></label>"
        b"<button>Log in</button></form></body></html>",
        "/done": b"<html><body><h1>Welcome</h1></body></html>",
    }

    def do_GET(self):
        body = self.PAGES.get(self.path.split("?")[0], b"")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.mark.playwright
async def test_converted_script_runs_in_a_real_browser(tmp_path):
    pytest.importorskip("playwright.async_api")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    script = _script(
        tmp_path,
        f"""\
        await page.goto("{base}/")
        await page.get_by_role("link", name="Sign in").click()
        await page.get_by_label("Email").fill("a@b.test")
        await page.get_by_role("button", name="Log in").click()
        await expect(page.get_by_role("heading")).to_have_text("Welcome")
        await page.goto("{base}/")
        await context.close()
        await browser.close()
        """,
    )
    _, out = _convert(tmp_path, script)
    spec = importlib.util.spec_from_file_location("real_browser_journey", out)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.SEPARATION_S = 0
    messages = []

    try:
        await module.journey(Context(messages.append, {}))
    finally:
        server.shutdown()
        server.server_close()

    host = f"127.0.0.1:{server.server_port}"
    assert _transactions(messages) == [f"Step 1 | {host}/", f"Step 2 | {host}/"]
    assert not [m for m in messages if m["type"] in ("error", "exception", "playwright_error")]
