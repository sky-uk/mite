"""Tests for ``mite_convert.har``, driven through its Python API.

Generated journeys run against local servers with mite_http, so these tests
need no browser and stay in the main CI run.
"""

import ast
import importlib.util
import itertools
import json
from pathlib import Path

import pytest

from mite.context import Context
from mite.exceptions import MiteError
from mite_convert.har import (
    UNKNOWN_REDIRECT_STATUS,
    HarConversionError,
    collect_secrets,
    har_convert_to_mite,
    host_allowed,
    is_static,
    select_requests,
    set_request_headers_dict,
)

SAMPLE_DIR = Path(__file__).parent.parent / "har"
SAMPLE_HAR = SAMPLE_DIR / "sample.har"
GOLDEN = Path(__file__).parent / "sample_journey.py"
SAMPLE_HOSTS = ["*.shop.example"]
SAMPLE_CONFIG = {
    "email": "load.test@example.com",
    "password": "replayed-password",
    "x_api_token": "tok_replayed_000",
    "authorization": "Bearer replayed",
}

_module_numbers = itertools.count()


# -- helpers -----------------------------------------------------------------


def _entry(
    url,
    method="GET",
    status=200,
    at=0.0,
    redirect_url="",
    request_headers=(),
    post_data=None,
    resource_type="fetch",
    pageref=None,
):
    """A HAR entry that started ``at`` seconds into the recording."""
    request = {
        "method": method,
        "url": url,
        "headers": [{"name": n, "value": v} for n, v in request_headers],
    }
    if post_data is not None:
        request["postData"] = post_data
    entry = {
        "_resourceType": resource_type,
        "startedDateTime": f"2026-01-01T00:{int(at // 60):02d}:{at % 60:06.3f}Z",
        "request": request,
        "response": {"status": status, "redirectURL": redirect_url, "headers": []},
    }
    if pageref:
        entry["pageref"] = pageref
    return entry


def _har(*entries, pages=()):
    return {"log": {"pages": list(pages), "entries": list(entries)}}


def _convert(tmp_path, hars, hosts, **kwargs):
    """Convert HAR dicts; returns the Conversion and the output path."""
    if isinstance(hars, dict):
        hars = [hars]
    paths = []
    for i, har in enumerate(hars):
        path = tmp_path / f"in{i}.har"
        path.write_text(json.dumps(har))
        paths.append(path)
    out = tmp_path / "journey.py"
    return har_convert_to_mite(paths, out, hosts, **kwargs), out


def _import_journey(path):
    name = f"generated_journey_{next(_module_numbers)}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # a small separation keeps the tests fast; it is an editable constant
    module.SEPARATION_S = 0.001
    return module


def _context(config=None):
    messages = []
    return Context(messages.append, dict(config or {})), messages


@pytest.fixture
def sample_out(tmp_path):
    out = tmp_path / "journey.py"
    har_convert_to_mite(SAMPLE_HAR, out, SAMPLE_HOSTS)
    return out


# -- selection ---------------------------------------------------------------


@pytest.mark.parametrize(
    "url,patterns,allowed",
    [
        ("https://shop.example/a", ["shop.example"], True),
        ("https://api.shop.example/a", ["*.shop.example"], True),
        ("https://shop.example.evil.test/a", ["shop.example"], False),
        ("http://mon.example:8000/x", ["mon.example"], True),
        ("http://mon.example:8000/x", ["mon.example:9000"], False),
        ("https://SHOP.example/a", ["shop.EXAMPLE"], True),
    ],
)
def test_host_allowed_matches_globs_ports_and_case(url, patterns, allowed):
    assert host_allowed(url, patterns) is allowed


@pytest.mark.parametrize(
    "entry,static",
    [
        ({"_resourceType": "image", "response": {}}, True),
        ({"_resourceType": "preflight", "response": {}}, True),
        ({"_resourceType": "xhr", "response": {"content": {"mimeType": "image/png"}}}, False),
        ({"response": {"content": {"mimeType": "text/css; charset=utf-8"}}}, True),
        ({"response": {"content": {"mimeType": "application/json"}}}, False),
    ],
)
def test_is_static_uses_resource_type_then_mime_type(entry, static):
    assert is_static(entry) is static


def test_headers_drop_cookie_content_length_encoding_and_pseudo_headers():
    entry = _entry(
        "https://x.test/",
        request_headers=[
            (":authority", "x"),
            ("Accept", "*/*"),
            ("Cookie", "session=abc"),
            ("content-length", "3"),
            # browsers offer br, which httpperf can't decode
            ("Accept-Encoding", "gzip, deflate, br, zstd"),
        ],
    )

    assert set_request_headers_dict(entry) == {"Accept": "*/*"}


def test_sample_keeps_listed_hosts_and_reports_the_rest(sample_out):
    source = sample_out.read_text()

    assert "#   api.shop.example (7)" in source
    assert "#   www.shop.example (2)" in source
    assert "# Dropped 6 static assets and CORS preflights" in source
    assert "#   analytics.example-ads.test (2)" in source
    assert "example-cdn.test" not in source


def test_include_static_keeps_same_host_assets(tmp_path):
    out = tmp_path / "journey.py"

    conversion = har_convert_to_mite(SAMPLE_HAR, out, SAMPLE_HOSTS, include_static=True)

    # the 9 requests plus site.css, app.js, tea.png and the preflight
    assert len(conversion.requests) == 13


def test_aborted_entries_are_skipped(tmp_path):
    har = _har(
        _entry("http://h.test/ok", at=0),
        _entry("http://h.test/aborted", status=0, at=1),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert [r.url for r in conversion.requests] == ["http://h.test/ok"]


def test_redirect_chain_collapses_into_one_request(tmp_path):
    har = _har(
        _entry("http://h.test/a", status=302, redirect_url="/b", at=0),
        _entry("http://h.test/b", status=301, redirect_url="http://h.test/c", at=1),
        _entry("http://h.test/c", status=201, at=2),
        _entry("http://h.test/gone", status=302, redirect_url="/nowhere", at=3),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert [(r.url, r.expected_status) for r in conversion.requests] == [
        ("http://h.test/a", "201"),
        ("http://h.test/gone", UNKNOWN_REDIRECT_STATUS),
    ]


def test_pageref_groups_requests_by_page(tmp_path):
    har = _har(
        _entry("http://h.test/a", at=0, pageref="p1"),
        _entry("http://h.test/b", at=1, pageref="p2"),
        _entry("http://h.test/c", at=2),
        pages=[{"id": "p1", "title": "Home"}, {"id": "p2", "title": "Basket"}],
    )

    _, out = _convert(tmp_path, har, ["h.test"])

    source = out.read_text()
    assert "    # Page 1: Home\n" in source
    assert "    # Page 2: Basket\n" in source
    assert "    # Requests not linked to a page\n" in source
    assert "'Page 2 | GET h.test/b'" in source
    assert "'GET h.test/c'" in source


# -- secrets -----------------------------------------------------------------


def test_collect_secrets_finds_headers_query_and_bodies():
    journey = select_requests(json.loads(SAMPLE_HAR.read_text()), SAMPLE_HOSTS)

    assert collect_secrets(journey.requests).keys == {
        "tok_abcdef123456": "x_api_token",
        "Bearer eyJhbGciOi.payload.sig": "authorization",
        "jane.doe@example.com": "email",
        "hunter2-secret": "password",
    }


def test_sample_output_has_no_recorded_secrets(sample_out):
    source = sample_out.read_text()

    for value in ["jane.doe", "hunter2-secret", "tok_abcdef123456", "eyJhbGciOi"]:
        assert value not in source


# -- the generated file ------------------------------------------------------


def test_sample_har_matches_expected_journey(sample_out):
    """test/convert/sample_journey.py is the reference output for sample.har.

    Regenerate it if the converter output changes on purpose, and review the
    diff by hand.
    """
    assert sample_out.read_text() == GOLDEN.read_text()


def test_output_uses_mite_http_not_mite_browser(sample_out):
    tree = ast.parse(sample_out.read_text())

    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "mite_http" in modules
    assert "mite_browser" not in modules


def test_each_har_becomes_a_journey_with_a_fixed_separation(tmp_path):
    hars = [
        _har(_entry("http://h.test/a", at=0), _entry("http://h.test/b", at=5)),
        _har(_entry("http://h.test/c", at=0)),
    ]

    conversion, out = _convert(tmp_path, hars, ["h.test"])

    module = _import_journey(out)
    assert len(conversion.journeys) == 2
    assert out.read_text().count("ensure_fixed_separation(SEPARATION_S)") == 3
    scenario = module.scenario()
    assert [spec for spec, _, _ in scenario] == [
        f"{module.__name__}:journey_c0",
        f"{module.__name__}:journey_c1",
    ]
    assert all(volume(0, 1) == module.JOURNEYS for _, _, volume in scenario)


def test_har_with_nothing_kept_gets_no_journey(tmp_path):
    hars = [_har(_entry("http://other.test/a")), _har(_entry("http://h.test/b"))]

    conversion, out = _convert(tmp_path, hars, ["h.test"])

    assert [j.source_name for j in conversion.journeys] == ["in1.har"]
    assert "journey_c1" not in out.read_text()


# -- errors ------------------------------------------------------------------


@pytest.mark.parametrize(
    "hosts,message",
    [
        (None, "no --allow-host given; nothing was written\n\n"),
        (["nope"], "no requests in sample.har match --allow-host=nope;"),
    ],
)
def test_host_errors_write_nothing(tmp_path, hosts, message):
    out = tmp_path / "journey.py"

    with pytest.raises(HarConversionError, match=message):
        har_convert_to_mite(SAMPLE_HAR, out, hosts)

    assert not out.exists()


def test_destination_is_never_overwritten(sample_out):
    before = sample_out.read_text()

    with pytest.raises(HarConversionError, match="already exists; refusing"):
        har_convert_to_mite(SAMPLE_HAR, sample_out, SAMPLE_HOSTS)

    assert sample_out.read_text() == before


def test_malformed_entry_is_a_conversion_error(tmp_path):
    har = _har(_entry("http://h.test/a"))
    del har["log"]["entries"][0]["request"]["method"]

    with pytest.raises(HarConversionError, match="is not a valid HAR: missing field 'method'"):
        _convert(tmp_path, har, ["h.test"])

    assert not (tmp_path / "journey.py").exists()


# -- running generated journeys ----------------------------------------------


def _sample_module(tmp_path, httpserver):
    """The sample HAR with both shop hosts pointed at the local server."""
    base = httpserver.url_for("").rstrip("/")
    text = SAMPLE_HAR.read_text()
    for host in ["https://www.shop.example", "https://api.shop.example"]:
        text = text.replace(host, base)
    har = tmp_path / "sample.har"
    har.write_text(text)
    out = tmp_path / "journey.py"
    har_convert_to_mite(har, out, ["localhost"])
    return _import_journey(out)


def _expect_sample_requests(httpserver, basket_status=304):
    login = '{"email":"load.test@example.com","password":"replayed-password"}'
    httpserver.expect_ordered_request("/", "GET").respond_with_data("<html></html>")
    httpserver.expect_ordered_request(
        "/api/login", "POST", data=login.encode()
    ).respond_with_data("{}")
    httpserver.expect_ordered_request(
        "/api/items",
        "GET",
        query_string={"session_token": "tok_replayed_000", "page": "1"},
        headers={"x-api-token": "tok_replayed_000", "authorization": "Bearer replayed"},
    ).respond_with_data("[]")
    httpserver.expect_ordered_request("/old", "GET").respond_with_data(
        "", status=302, headers={"Location": httpserver.url_for("/new")}
    )
    httpserver.expect_ordered_request("/new", "GET").respond_with_data("{}")
    httpserver.expect_ordered_request(
        "/basket", "GET", query_string="email=load.test%40example.com"
    ).respond_with_data("<html></html>")
    httpserver.expect_ordered_request(
        "/api/basket/1", "PUT", data=b"name=tea&n=2"
    ).respond_with_data("{}")
    httpserver.expect_ordered_request("/api/basket", "GET").respond_with_data(
        "", status=basket_status
    )
    httpserver.expect_ordered_request("/api/basket/1", "DELETE").respond_with_data(
        "", status=204
    )
    httpserver.expect_ordered_request("/health", "HEAD").respond_with_data("")


async def test_sample_journey_replays_the_recorded_requests(tmp_path, httpserver):
    module = _sample_module(tmp_path, httpserver)
    _expect_sample_requests(httpserver)
    ctx, messages = _context(SAMPLE_CONFIG)

    await module.journey_c0(ctx)

    httpserver.check_assertions()
    home = httpserver.log[0][0]
    assert home.headers["User-Agent"] == "Mozilla/5.0"
    assert "Cookie" not in home.headers
    assert not any(m["type"] in ("error", "exception") for m in messages)


async def test_sample_journey_fails_on_unexpected_status(tmp_path, httpserver):
    module = _sample_module(tmp_path, httpserver)
    # a recorded 304 accepts 200 or 304 only
    _expect_sample_requests(httpserver, basket_status=404)
    ctx, _ = _context(SAMPLE_CONFIG)

    with pytest.raises(MiteError) as excinfo:
        await module.journey_c0(ctx)

    assert excinfo.value.fields["status_code"] == 404
    assert [r.path for r, _ in httpserver.log][-1] == "/api/basket"


async def test_sample_journey_needs_config_for_secrets(tmp_path, httpserver):
    module = _sample_module(tmp_path, httpserver)
    httpserver.expect_request("/").respond_with_data("<html></html>")
    ctx, _ = _context({k: v for k, v in SAMPLE_CONFIG.items() if k != "password"})

    with pytest.raises(MiteError, match="Missing config 'password': set MITE_CONF_password"):
        await module.journey_c0(ctx)


async def test_journey_runs_every_supported_method(tmp_path, httpserver):
    body = '{"k":1}'
    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    entries = []
    for i, method in enumerate(methods):
        with_body = method in ("POST", "PUT", "PATCH")
        entries.append(
            _entry(
                httpserver.url_for(f"/{method.lower()}"),
                method=method,
                at=i,
                post_data={"mimeType": "application/json", "text": body}
                if with_body
                else None,
            )
        )
        httpserver.expect_request(f"/{method.lower()}", method).respond_with_data("ok")
    _, out = _convert(tmp_path, _har(*entries), ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    assert [r.method for r, _ in httpserver.log] == methods
