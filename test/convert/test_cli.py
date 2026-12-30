"""Tests for ``mite convert``, driven through ``main([...])``.

The messages are asserted in full, because they are the interface: a user
reads them and a script may match them.
"""

import ast
import json
import unittest.mock as mock
from pathlib import Path

import pytest

from mite.cli import command as cli_command
from mite_convert import cli

REPO = Path(__file__).parent.parent.parent
SAMPLE_HAR = REPO / "test" / "har" / "sample.har"


@pytest.fixture(autouse=True)
def _quiet_process_setup():
    # main() would configure logging and put the working directory on
    # sys.path, which would leak into later tests
    with mock.patch.object(cli_command, "setup_logging"), mock.patch.object(
        cli_command, "configure_python_path"
    ):
        yield


def run(*args):
    """The exit message of ``mite convert ARGS``, or None when it succeeds."""
    try:
        cli.main(["convert", *args])
    except SystemExit as exit_:
        return exit_.code
    return None


@pytest.fixture
def dest(tmp_path):
    return tmp_path / "journey.py"


# -- errors ----------------------------------------------------------------


@pytest.mark.parametrize("to", ["playwright", "browser"])
def test_har_source_with_a_page_target_is_a_usage_error(to, dest):
    message = run(f"--to={to}", str(SAMPLE_HAR), str(dest))

    assert message == (
        "mite: a HAR has no page; --to=playwright and --to=browser need a"
        " codegen .py script"
    )
    assert not dest.exists()


def test_unknown_to_value_names_the_choices(dest):
    message = run("--to=jmeter", str(SAMPLE_HAR), str(dest))

    assert message == "mite: --to must be http, playwright or browser, got 'jmeter'"
    assert not dest.exists()


def test_unknown_to_value_wins_over_the_source_extension(dest):
    message = run("--to=jmeter", "notes.txt", str(dest))

    assert message == "mite: --to must be http, playwright or browser, got 'jmeter'"


@pytest.mark.parametrize("source", ["notes.txt", "recording", "archive.har.gz"])
def test_unknown_extension_is_a_usage_error(source, dest):
    message = run(source, str(dest))

    assert message == (
        f"mite: cannot infer input type from '{source}'; expected .har or .py"
    )


CODEGEN_SAMPLE = REPO / "test" / "convert" / "codegen_sample.py"


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            ["--to=http"],
            "a script converts to playwright only; to get http requests,"
            " record a HAR with it (see docs/convert.md) and convert the HAR",
        ),
        (
            ["--to=browser"],
            "--to=browser is not available yet; use --to=playwright, or"
            " record a HAR with the script and convert that to http",
        ),
        (["--allow-host=h.test"], "--allow-host and --include-static apply to a .har only"),
    ],
)
def test_py_source_option_errors(args, expected, dest):
    message = run(*args, str(CODEGEN_SAMPLE), str(dest))

    assert message == f"mite: {expected}"
    assert not dest.exists()


@pytest.mark.parametrize("args", [[], ["--to=playwright"]])
def test_py_source_converts_to_a_playwright_journey(args, dest, capsys):
    message = run(*args, str(CODEGEN_SAMPLE), str(dest))

    assert message is None
    assert f"Wrote a journey with 2 steps to {dest}." in capsys.readouterr().out
    assert "@mite_playwright" in dest.read_text()


def test_one_step_is_singular(tmp_path, dest, capsys):
    script = tmp_path / "codegen.py"
    script.write_text(
        CODEGEN_SAMPLE.read_text().replace(
            '    await page.goto("https://www.shop.example/basket?ref=nav")\n', ""
        )
    )

    assert run(str(script), str(dest)) is None
    assert f"Wrote a journey with 1 step to {dest}." in capsys.readouterr().out


def test_py_source_is_given_alone(dest):
    message = run(str(CODEGEN_SAMPLE), str(SAMPLE_HAR), str(dest))

    assert message == "mite: give one .py script, on its own"


def test_py_source_that_is_not_playwright_is_a_one_line_error(tmp_path, dest):
    script = tmp_path / "notes.py"
    script.write_text("print('never run')\n")

    message = run(str(script), str(dest))

    assert message == (
        f"mite: {script} is not a Playwright script: it doesn't import"
        " playwright.async_api"
    )


def test_missing_har_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "missing.har"

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == f"mite: cannot read {har}: No such file or directory"
    assert not dest.exists()


def test_unreadable_har_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "locked.har"
    har.write_text("{}")
    har.chmod(0)

    try:
        message = run("--allow-host=h.test", str(har), str(dest))
    finally:
        har.chmod(0o600)

    if message is None:
        pytest.skip("this user can read a mode 0 file")
    assert message == f"mite: cannot read {har}: Permission denied"
    assert not dest.exists()


def test_har_that_is_a_directory_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "dir.har"
    har.mkdir()

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == f"mite: cannot read {har}: Is a directory"


def test_invalid_json_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "broken.har"
    har.write_text('{"log": ')

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == (
        f"mite: {har} is not valid JSON: Expecting value: line 1 column 9"
    )
    assert not dest.exists()


@pytest.mark.parametrize("content", ['{"hello": "world"}', "[1]", "[]", '{"log": {}}'])
def test_json_that_is_not_a_har_is_a_one_line_error(content, tmp_path, dest):
    har = tmp_path / "other.har"
    har.write_text(content)

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == f"mite: {har} is not a HAR recording: it has no log.entries"
    assert not dest.exists()


def test_entry_missing_a_field_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "bad.har"
    har.write_text(
        '{"log": {"entries": [{"startedDateTime": "2026-01-01T00:00:00Z",'
        ' "request": {"url": "http://h.test/"}, "response": {"status": 200}}]}}'
    )

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == "mite: bad.har is not a valid HAR: missing field 'method'"
    assert not dest.exists()


def test_internal_type_error_is_not_swallowed(dest):
    with mock.patch.object(cli, "har_convert_to_mite", side_effect=TypeError("bug")):
        with pytest.raises(TypeError, match="bug"):
            cli.main(["convert", "--allow-host=h.test", str(SAMPLE_HAR), str(dest)])


def test_invalid_started_date_time_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "bad.har"
    har.write_text(
        '{"log": {"entries": [{"startedDateTime": "yesterday",'
        ' "request": {"method": "GET", "url": "http://h.test/"},'
        ' "response": {"status": 200}}]}}'
    )

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message == (
        "mite: bad.har is not a valid HAR: Invalid isoformat string: 'yesterday'"
    )


def test_empty_recording_without_hosts_is_a_one_line_error(tmp_path, dest):
    har = tmp_path / "empty.har"
    har.write_text('{"log": {"entries": []}}')

    message = run(str(har), str(dest))

    assert message == "mite: empty.har has no requests; nothing was written"
    assert not dest.exists()


def test_no_allow_host_writes_nothing_and_prints_the_host_report(dest):
    message = run(str(SAMPLE_HAR), str(dest))

    assert message == (
        "mite: no --allow-host given; nothing was written\n"
        "\n"
        "Hosts in sample.har (request counts, 6 static assets not counted):\n"
        "     10  api.shop.example\n"
        "      2  www.shop.example\n"
        "      2  analytics.example-ads.test\n"
        "\n"
        "Choose the hosts you want to test, for example: mite convert"
        f" --allow-host=api.shop.example {SAMPLE_HAR} {dest}"
    )
    assert not dest.exists()


def test_no_request_matching_writes_nothing(dest):
    message = run("--allow-host=nope.test,other.test", str(SAMPLE_HAR), str(dest))

    assert message == (
        "mite: no requests in sample.har match"
        " --allow-host=nope.test,other.test; nothing was written"
    )
    assert not dest.exists()


def test_existing_dest_is_refused_and_left_alone(dest):
    dest.write_text("mine\n")

    message = run("--allow-host=api.shop.example", str(SAMPLE_HAR), str(dest))

    assert message == f"mite: {dest} already exists; refusing to overwrite"
    assert dest.read_text() == "mine\n"


def test_no_arguments_exits_non_zero():
    with pytest.raises(SystemExit) as exit_:
        cli.main(["convert"])

    assert exit_.value.code not in (0, None)
    assert "mite convert [options] SOURCE_AND_DEST..." in str(exit_.value.code)


def test_one_path_is_a_usage_error():
    assert run(str(SAMPLE_HAR)) == "mite: give at least one SOURCE and a DEST"


# -- conversion ------------------------------------------------------------


def test_conversion_writes_a_journey_and_says_so(dest, capsys):
    message = run("--allow-host=*.shop.example", str(SAMPLE_HAR), str(dest))

    assert message is None
    out = capsys.readouterr().out
    assert out.startswith(f"Wrote 9 requests in 1 journey to {dest}.")
    assert "Check it for credentials before you share or commit it." in out
    source = dest.read_text()
    compile(source, str(dest), "exec")
    assert "async def journey_c0(ctx):" in source
    assert "analytics.example-ads.test" in source.split("async def")[0]


def test_several_hars_give_one_journey_each(tmp_path, dest, capsys):
    second = tmp_path / "second.har"
    second.write_bytes(SAMPLE_HAR.read_bytes())

    message = run("--allow-host=*.shop.example", str(SAMPLE_HAR), str(second), str(dest))

    assert message is None
    assert f"Wrote 18 requests in 2 journeys to {dest}." in capsys.readouterr().out
    assert "async def journey_c1(ctx):" in dest.read_text()


def test_hosts_are_comma_separated_and_trimmed(dest):
    message = run("--allow-host=api.shop.example, www.shop.example", str(SAMPLE_HAR), str(dest))

    assert message is None
    assert "# Kept" in dest.read_text()
    assert "www.shop.example" in dest.read_text()


def test_include_static_keeps_same_host_assets(dest):
    run("--allow-host=*.shop.example", "--include-static", str(SAMPLE_HAR), str(dest))

    assert "/static/site.css" in dest.read_text()


def test_explicit_http_target_is_the_default(tmp_path):
    default, explicit = tmp_path / "a.py", tmp_path / "b.py"

    run("--allow-host=*.shop.example", str(SAMPLE_HAR), str(default))
    run("--allow-host=*.shop.example", "--to=http", str(SAMPLE_HAR), str(explicit))

    assert default.read_text() == explicit.read_text()


def test_har_extension_is_case_insensitive(tmp_path, dest):
    har = tmp_path / "SESSION.HAR"
    har.write_bytes(SAMPLE_HAR.read_bytes())

    assert run("--allow-host=api.shop.example", str(har), str(dest)) is None


# -- isolation ---------------------------------------------------------------


def test_converter_imports_no_browser_package():
    package = REPO / "mite_convert"

    def imported(path):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                yield from (a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                yield (node.module or "").split(".")[0]

    for module in ("har.py", "cli.py"):
        assert not {"playwright", "bs4", "jinja2"} & set(imported(package / module))


def test_null_request_headers_and_page_title_convert_through_the_cli(tmp_path, dest):
    har = tmp_path / "nulls.har"
    har.write_text(
        '{"log": {"pages": [{"id": "p", "title": null}], "entries": [{"pageref": "p",'
        ' "startedDateTime": "2026-01-01T00:00:00Z",'
        ' "request": {"method": "GET", "url": "http://h.test/", "headers": null},'
        ' "response": {"status": 200}}]}}'
    )

    message = run("--allow-host=h.test", str(har), str(dest))

    assert message is None
    compile(dest.read_text(), str(dest), "exec")
