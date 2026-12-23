"""Tests for ``mite_convert.har``, driven through its Python API.

Generated journeys run against local servers with mite_http, so these tests
need no browser and stay in the main CI run.
"""

import ast
import importlib.util
import itertools
import json
import os
import re
import stat
import time
from pathlib import Path

import pytest
from pytest_httpserver import HTTPServer
from werkzeug import Response

from mite.context import Context
from mite.exceptions import MiteError
from mite_convert.har import (
    EMAIL_RE,
    MAX_REDIRECT_HOPS,
    UNVERIFIED_EXPECTED_STATUS,
    HarConversionError,
    Secrets,
    collect_secrets,
    har_convert_to_mite,
    host_allowed,
    is_sensitive_name,
    is_static,
    select_requests,
    set_request_headers_dict,
)

SAMPLE_DIR = Path(__file__).parent.parent / "har"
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


def _load_sample():
    return json.loads((SAMPLE_DIR / "sample.har").read_text())


def _entry(
    url,
    set_cookies=(),
    method="GET",
    status=200,
    at=0.0,
    redirect_url="",
    location=None,
    request_headers=(),
    post_data=None,
    resource_type="fetch",
    pageref=None,
    extra=None,
):
    """A HAR entry that started ``at`` seconds into the recording."""
    request = {
        "method": method,
        "url": url,
        "headers": [{"name": n, "value": v} for n, v in request_headers],
    }
    if post_data is not None:
        request["postData"] = post_data
    response = {"status": status, "redirectURL": redirect_url, "headers": []}
    response["headers"] += [
        {"name": "Set-Cookie", "value": f"{n}=v; Path=/"} for n in set_cookies
    ]
    if location is not None:
        response["headers"].append({"name": "Location", "value": location})
    entry = {
        "_resourceType": resource_type,
        "startedDateTime": f"2026-01-01T00:{int(at // 60):02d}:{at % 60:06.3f}Z",
        "request": request,
        "response": response,
    }
    if pageref:
        entry["pageref"] = pageref
    entry.update(extra or {})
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
    conversion = har_convert_to_mite(paths, out, hosts, **kwargs)
    return conversion, out


def _import_journey(path):
    tree = ast.parse(path.read_text())
    # python -O strips assert statements, so checks must not use them
    assert not any(isinstance(node, ast.Assert) for node in ast.walk(tree))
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


def _base(server):
    return server.url_for("").rstrip("/")


@pytest.fixture
def unlisted_server():
    """A second listener on a host name the tests never allow."""
    server = HTTPServer(host="127.0.0.1", port=0)
    server.start()
    yield server
    server.clear()
    if server.is_running():
        server.stop()


@pytest.fixture
def sample_out(tmp_path):
    """The sample HAR converted with the usual hosts; returns the output."""
    out = tmp_path / "journey.py"
    har_convert_to_mite(SAMPLE_DIR / "sample.har", out, SAMPLE_HOSTS)
    return out


# -- unit behaviour kept from the old converter ------------------------------


@pytest.mark.parametrize(
    "url,patterns,allowed",
    [
        ("https://shop.example/a", ["shop.example"], True),
        ("https://api.shop.example/a", ["*.shop.example"], True),
        ("https://shop.example.evil.test/a", ["shop.example"], False),
        ("http://mon.example:8000/x", ["mon.example"], True),
        ("http://mon.example:8000/x", ["mon.example:8000"], True),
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
        (
            {
                "_resourceType": "xhr",
                "response": {"content": {"mimeType": "image/png"}},
            },
            False,
        ),
        ({"response": {"content": {"mimeType": "text/css; charset=utf-8"}}}, True),
        ({"response": {"content": {"mimeType": "application/json"}}}, False),
        ({"response": {}}, False),
    ],
)
def test_is_static_uses_resource_type_then_mime_type(entry, static):
    assert is_static(entry) is static


def test_headers_drop_cookie_content_length_and_pseudo_headers():
    entry = _entry(
        "https://x.test/",
        request_headers=[
            (":authority", "x"),
            ("Accept", "*/*"),
            ("Cookie", "session=abc"),
            ("content-length", "3"),
            ("X-Custom", "kept"),
        ],
    )

    assert set_request_headers_dict(entry) == {"Accept": "*/*", "X-Custom": "kept"}


def test_secrets_expression_and_redact_replace_values_with_config_keys():
    secrets = Secrets()
    secrets.add("x-api-token", "tok_abcdef123456")
    secrets.add("email", "a.b@example.com")
    secrets.add("short", "stream")  # too short, would match ordinary text

    assert secrets.keys == {
        "tok_abcdef123456": "x_api_token",
        "a.b@example.com": "email",
    }
    assert secrets.expression("plain") == "'plain'"
    assert secrets.expression("tok_abcdef123456") == "_config(ctx, 'x_api_token')"
    assert secrets.expression("u=a.b%40example.com&s=stream") == (
        "'u=' + quote(_config(ctx, 'email'), safe=\"\") + '&s=stream'"
    )
    assert secrets.redact("/x?t=tok_abcdef123456") == "/x?t=<x_api_token>"


def test_secret_keys_stay_unique_per_value():
    secrets = Secrets()
    secrets.add("x-api-token", "first-token-value")
    secrets.add("x-api-token", "second-token-value")
    secrets.add("x-api-token", "first-token-value")

    assert list(secrets.keys.values()) == ["x_api_token", "x_api_token_2"]


def test_collect_secrets_finds_headers_query_and_bodies():
    journey = select_requests(_load_sample(), SAMPLE_HOSTS)

    assert collect_secrets(journey.requests).keys == {
        "jane.doe@example.com": "email",
        "hunter2-secret": "password",
        "tok_abcdef123456": "x_api_token",
        "Bearer eyJhbGciOi.payload.sig": "authorization",
    }


# -- host selection, static filtering and the host report --------------------


def test_sample_har_keeps_only_listed_hosts_and_reports_the_rest(sample_out):
    source = sample_out.read_text()

    assert "#   api.shop.example (7)" in source
    assert "#   www.shop.example (2)" in source
    assert "# Dropped 6 static assets and CORS preflights" in source
    assert "# Dropped 2 requests to hosts not in --allow-host:" in source
    assert "#   analytics.example-ads.test (2)" in source
    assert "example-cdn.test" not in source


def test_include_static_keeps_same_host_assets_only(tmp_path):
    conversion, out = _convert(
        tmp_path,
        _load_sample(),
        ["*.shop.example", "x.test"],
        include_static=True,
    )

    # 9 requests plus site.css, app.js, tea.png and the preflight; the CDN
    # assets are on another host
    assert len(conversion.requests) == 13
    assert "/static/site.css" in out.read_text()
    assert "Dropped 6 static" not in out.read_text()


def test_aborted_entries_are_skipped(tmp_path):
    har = _har(
        _entry("http://h.test/ok", at=0),
        _entry("http://h.test/aborted", status=0, at=1),
        _entry("http://h.test/aborted2", status=-1, at=2),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert [r.url for r in conversion.requests] == ["http://h.test/ok"]


@pytest.mark.parametrize(
    "hosts,message",
    [
        (None, "no --allow-host given; nothing was written\n\n"),
        (["nope"], "no requests in sample.har match --allow-host=nope;"
         " nothing was written"),
    ],
)
def test_host_errors_write_nothing(tmp_path, hosts, message):
    out = tmp_path / "journey.py"

    with pytest.raises(HarConversionError) as excinfo:
        har_convert_to_mite(SAMPLE_DIR / "sample.har", out, hosts)

    assert message in str(excinfo.value)
    assert not out.exists()


def test_missing_hosts_error_is_the_host_report(tmp_path):
    out = tmp_path / "journey.py"

    with pytest.raises(HarConversionError) as excinfo:
        har_convert_to_mite(SAMPLE_DIR / "sample.har", out)

    text = str(excinfo.value)
    first, blank, report_title, *_ = text.splitlines()
    assert (first, blank) == ("no --allow-host given; nothing was written", "")
    assert report_title == (
        "Hosts in sample.har (request counts, 6 static assets not counted):"
    )
    for host in [
        "api.shop.example",
        "www.shop.example",
        "analytics.example-ads.test",
    ]:
        assert host in text
    assert "cdn.example-cdn.test" not in text
    # the busiest host is suggested
    assert text.splitlines()[-1] == (
        "Choose the hosts you want to test, for example: mite convert"
        f" --allow-host=api.shop.example {SAMPLE_DIR / 'sample.har'} {out}"
    )


def test_destination_is_private_and_never_overwritten(tmp_path, sample_out):
    mode = stat.S_IMODE(sample_out.stat().st_mode)
    before = sample_out.read_text()

    with pytest.raises(HarConversionError, match="already exists; refusing"):
        har_convert_to_mite(SAMPLE_DIR / "sample.har", sample_out, SAMPLE_HOSTS)

    assert mode == 0o600
    assert sample_out.read_text() == before


def test_real_recording_converts_to_valid_python(tmp_path):
    out = tmp_path / "journey.py"

    conversion = har_convert_to_mite(
        Path(__file__).parent.parent / "test.har",
        out,
        ["confluence.atlassian.com"],
    )

    source = out.read_text()
    ast.parse(source)
    assert len(conversion.requests) == 21
    assert source.count("ensure_fixed_separation(SEPARATION_S or ") == 21


# -- the generated file ------------------------------------------------------


def test_sample_har_matches_expected_journey(sample_out):
    """test/convert/sample_journey.py is the reference output for sample.har.

    Regenerate it if the converter output changes on purpose, and review the
    diff by hand.
    """
    assert sample_out.read_text() == GOLDEN.read_text()


def test_sample_output_has_no_recorded_secrets(sample_out):
    source = sample_out.read_text()

    for value in [
        "jane.doe@example.com",
        "jane.doe%40example.com",
        "hunter2-secret",
        "tok_abcdef123456",
        "eyJhbGciOi",
        "session=abc",
    ]:
        assert value not in source


def test_secrets_in_redirects_and_names_are_redacted(tmp_path):
    token = "tok_abcdef123456"
    har = _har(
        _entry(
            f"http://h.test/old?session_token={token}",
            status=302,
            redirect_url="http://other.test/sso",
            at=0,
        ),
        _entry(
            "http://h.test/api",
            at=1,
            request_headers=[("x-api-token", token)],
        ),
    )

    _, out = _convert(tmp_path, har, ["h.test"])

    assert token not in out.read_text()


def test_header_hints_use_current_commands(sample_out):
    source = sample_out.read_text()

    assert "#   mite journey <module>:journey_c0 --runs=1" in source
    assert "#   mite scenario <module>:scenario" in source


def test_output_imports_no_browser_and_uses_mite_http(sample_out):
    tree = ast.parse(sample_out.read_text())

    modules = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }
    assert "mite_http" in modules
    assert "mite_browser" not in modules
    assert "ctx.browser" not in sample_out.read_text()


def test_pageref_groups_requests_by_page(tmp_path):
    pages = [
        {"id": "page_1", "title": "Home"},
        {"id": "page_2", "title": "Basket"},
    ]
    har = _har(
        _entry("http://h.test/a", at=0, pageref="page_1"),
        _entry("http://h.test/b", at=1, pageref="page_2"),
        _entry("http://h.test/c", at=2),
        pages=pages,
    )

    conversion, out = _convert(tmp_path, har, ["h.test"])

    source = out.read_text()
    assert [(r.page_no, r.page_title) for r in conversion.requests] == [
        (1, "Home"),
        (2, "Basket"),
        (0, ""),
    ]
    assert "    # Page 1: Home\n" in source
    assert "    # Page 2: Basket\n" in source
    assert "    # Requests not linked to a page\n" in source
    assert "'Page 1 | GET h.test/a'" in source
    assert "'Page 2 | GET h.test/b'" in source
    assert "'GET h.test/c'" in source


# -- constants and scenario --------------------------------------------------


def test_constant_block_has_one_target_tps_per_journey(tmp_path):
    hars = [
        _har(_entry("http://h.test/a", at=0), _entry("http://h.test/b", at=1)),
        _har(_entry("http://h.test/c", at=0)),
    ]

    conversion, out = _convert(tmp_path, hars, ["h.test"])

    source = out.read_text()
    assert len(conversion.journeys) == 2
    assert re.findall(r"^TARGET_TPS_c\d+ = 1 ", source, re.M) == [
        "TARGET_TPS_c0 = 1 ",
        "TARGET_TPS_c1 = 1 ",
    ]
    assert "SEPARATION_S = 1\n" in source
    assert "RECORDED_GAPS_S_c0 = [1.0, 0.0]\n" in source
    assert "RECORDED_GAPS_S_c1 = [0.0]\n" in source
    assert "async def journey_c0(ctx)" in source
    assert "async def journey_c1(ctx)" in source
    module = _import_journey(out)
    assert [spec for spec, _, _ in module.scenario()] == [
        f"{module.__name__}:journey_c0",
        f"{module.__name__}:journey_c1",
    ]


def test_recorded_gaps_match_the_sample_timing(sample_out):
    module = _import_journey(sample_out)

    # gap to the next kept request; the last one has none
    assert module.RECORDED_GAPS_S_c0 == [1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 0.5, 1.0, 0.0]
    assert sample_out.read_text().count("SEPARATION_S or RECORDED_GAPS_S_c0[") == 9


@pytest.mark.parametrize(
    "separation,target_tps,journeys",
    [
        (1, 1, 1),
        (1, 5, 5),
        (1, 0.5, 1),
        (1, 12.5, 13),
        (2, 1, 2),  # edited after generation: the length is read at run time
        (0, 1, 1),  # recorded gaps total 7s over 9 requests
        (0, 5, 4),
    ],
)
def test_scenario_sizes_journeys_from_constants_at_run_time(
    sample_out, separation, target_tps, journeys
):
    module = _import_journey(sample_out)
    module.SEPARATION_S = separation
    module.TARGET_TPS_c0 = target_tps

    ((spec, datapool, volume_model),) = module.scenario()

    assert spec == f"{module.__name__}:journey_c0"
    assert datapool is None
    assert volume_model.duration == module.DURATION_S
    assert volume_model(0, 1) == journeys


def test_scenario_runs_one_journey_when_there_is_no_time_to_size_by(tmp_path):
    _, out = _convert(tmp_path, _har(_entry("http://h.test/a")), ["h.test"])
    module = _import_journey(out)
    module.SEPARATION_S = 0
    module.TARGET_TPS_c0 = 9

    ((_, _, volume_model),) = module.scenario()

    assert volume_model(0, 1) == 1


# -- running generated journeys ----------------------------------------------


def _sample_module(tmp_path, httpserver):
    """The sample HAR with both shop hosts pointed at the local server."""
    text = (SAMPLE_DIR / "sample.har").read_text()
    for host in ["https://www.shop.example", "https://api.shop.example"]:
        text = text.replace(host, _base(httpserver))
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
    requests = [request for request, _ in httpserver.log]
    assert [(r.method, r.path) for r in requests] == [
        ("GET", "/"),
        ("POST", "/api/login"),
        ("GET", "/api/items"),
        ("GET", "/old"),
        ("GET", "/new"),
        ("GET", "/basket"),
        ("PUT", "/api/basket/1"),
        ("GET", "/api/basket"),
        ("DELETE", "/api/basket/1"),
        ("HEAD", "/health"),
    ]
    home, login = requests[0], requests[1]
    assert home.headers["User-Agent"] == "Mozilla/5.0"
    assert "Cookie" not in home.headers
    assert login.content_type == "application/json"
    assert login.content_length == len(login.get_data())
    assert not any(m["type"] in ("error", "exception") for m in messages)


async def test_sample_journey_fails_on_unexpected_status(tmp_path, httpserver):
    module = _sample_module(tmp_path, httpserver)
    # a recorded 304 accepts 200 or 304 only
    _expect_sample_requests(httpserver, basket_status=404)
    ctx, messages = _context(SAMPLE_CONFIG)

    with pytest.raises(MiteError) as excinfo:
        await module.journey_c0(ctx)

    assert excinfo.value.fields["status_code"] == 404
    assert excinfo.value.fields["expected_status"] == [200, 304]
    assert [m["status_code"] for m in messages if m["type"] == "error"] == [404]
    # the journey stops at the failing request, before the later DELETE and HEAD
    assert [r.path for r, _ in httpserver.log][-1] == "/api/basket"


async def test_sample_journey_needs_config_for_secrets(tmp_path, httpserver):
    module = _sample_module(tmp_path, httpserver)
    httpserver.expect_request("/").respond_with_data("<html></html>")
    ctx, _ = _context({k: v for k, v in SAMPLE_CONFIG.items() if k != "password"})

    with pytest.raises(
        MiteError, match="Missing config 'password': set MITE_CONF_password"
    ):
        await module.journey_c0(ctx)

    assert [r.path for r, _ in httpserver.log] == ["/"]


async def test_journey_runs_every_supported_method(tmp_path, httpserver):
    body = '{"k":1,"s":"\u00e9"}'  # compact, as a browser sends it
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
                request_headers=[
                    ("Content-Type", "application/json"),
                    # deliberately wrong; must not reach the server
                    ("Content-Length", "999"),
                ]
                if with_body
                else [],
            )
        )
        if with_body:
            httpserver.expect_request(
                f"/{method.lower()}", method, data=body.encode()
            ).respond_with_data("ok")
        else:
            httpserver.expect_request(f"/{method.lower()}", method).respond_with_data(
                "ok"
            )
    _, out = _convert(tmp_path, _har(*entries), ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    assert [r.method for r, _ in httpserver.log] == methods
    for request, response in httpserver.log:
        assert response.status_code == 200
        if request.method in ("POST", "PUT", "PATCH"):
            assert request.content_length == len(body.encode())


@pytest.mark.parametrize(
    "recorded,replayed,ok",
    [
        (200, 500, False),
        (304, 200, True),
        (304, 304, True),
        (304, 301, False),
        (304, 204, False),
    ],
)
async def test_journey_checks_the_recorded_status(
    tmp_path, httpserver, recorded, replayed, ok
):
    httpserver.expect_request("/checked").respond_with_data("", status=replayed)
    httpserver.expect_request("/after").respond_with_data("ok")
    har = _har(
        _entry(httpserver.url_for("/checked"), status=recorded, at=0),
        _entry(httpserver.url_for("/after"), at=1),
    )
    _, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    if ok:
        await _import_journey(out).journey_c0(ctx)
        assert [r.path for r, _ in httpserver.log] == ["/checked", "/after"]
    else:
        with pytest.raises(MiteError) as excinfo:
            await _import_journey(out).journey_c0(ctx)
        assert excinfo.value.fields["status_code"] == replayed
        # the journey stops at the failing request
        assert [r.path for r, _ in httpserver.log] == ["/checked"]


# -- cookies -----------------------------------------------------------------


async def test_cookies_carry_across_requests_and_not_between_journeys(
    tmp_path, httpserver
):
    login = _entry(
        httpserver.url_for("/login"),
        method="POST",
        at=0,
        post_data={"mimeType": "text/plain", "text": "x"},
    )
    profile = _entry(
        httpserver.url_for("/profile"),
        at=1,
        # the recorded value must not be replayed; the jar holds a fresh one
        request_headers=[("Cookie", "sid=recorded-old-value")],
    )
    other = _entry(httpserver.url_for("/profile"), at=0)
    httpserver.expect_request("/login", "POST").respond_with_data(
        "", headers={"Set-Cookie": "sid=fresh-value-1; Path=/"}
    )
    httpserver.expect_request("/profile").respond_with_data("ok")
    _, out = _convert(
        tmp_path, [_har(login, profile), _har(other)], ["localhost"]
    )
    module = _import_journey(out)
    ctx0, _ = _context()
    ctx1, _ = _context()

    await module.journey_c0(ctx0)
    await module.journey_c1(ctx1)

    seen = [(r.path, r.cookies.get("sid")) for r, _ in httpserver.log]
    assert seen == [
        ("/login", None),
        ("/profile", "fresh-value-1"),
        ("/profile", None),
    ]


def test_cookies_set_before_the_recording_are_reported_not_replayed(tmp_path):
    har = _har(
        _entry(
            "http://h.test/a",
            request_headers=[("Cookie", "consent=yes-please; sid=old-secret-value")],
            at=0,
        ),
        _entry("http://h.test/b", at=1),
    )

    conversion, out = _convert(tmp_path, har, ["h.test"])

    source = out.read_text()
    assert conversion.journeys[0].initial_cookies == ["consent", "sid"]
    assert "sent cookies that no earlier response" in source
    assert "consent, sid" in source
    assert "old-secret-value" not in source
    assert "yes-please" not in source


def test_cookie_on_a_later_request_with_no_earlier_set_cookie_is_reported(tmp_path):
    har = _har(
        _entry("http://h.test/a", at=0),
        _entry(
            "http://h.test/b",
            request_headers=[("Cookie", "ab_bucket=treatment-7")],
            at=1,
        ),
    )

    conversion, out = _convert(tmp_path, har, ["h.test"])

    assert conversion.journeys[0].initial_cookies == ["ab_bucket"]
    assert "ab_bucket" in out.read_text()
    assert "treatment-7" not in out.read_text()


@pytest.mark.parametrize(
    "setter_url,reported",
    [
        ("http://h.test/login", []),  # replayed response set it
        ("http://elsewhere.test/login", ["sid"]),  # dropped host: never replayed
    ],
    ids=["set-by-replayed-response", "set-by-dropped-host"],
)
def test_cookie_set_by_an_earlier_response_is_not_reported(
    tmp_path, setter_url, reported
):
    har = _har(
        _entry(setter_url, at=0, set_cookies=["sid"]),
        _entry(
            "http://h.test/b",
            request_headers=[("Cookie", "sid=issued-in-journey")],
            at=1,
        ),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert conversion.journeys[0].initial_cookies == reported


# -- the redirect rule -------------------------------------------------------


async def test_redirect_to_an_unlisted_host_is_not_followed(
    tmp_path, httpserver, unlisted_server
):
    sso = unlisted_server.url_for("/sso")
    httpserver.expect_request("/start").respond_with_data(
        "", status=302, headers={"Location": sso}
    )
    httpserver.expect_request("/after").respond_with_data("ok")
    har = _har(
        _entry(httpserver.url_for("/start"), status=302, redirect_url=sso, at=0),
        _entry(sso, at=0.1),
        _entry(httpserver.url_for("/after"), at=1),
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    # the unlisted listener is never contacted; the journey goes on
    assert unlisted_server.log == []
    assert [r.path for r, _ in httpserver.log] == ["/start", "/after"]
    (start, after) = conversion.requests
    assert (start.follow_redirects, start.expected_status) == (False, "302")
    assert after.follow_redirects is True
    (redirect,) = conversion.journeys[0].not_followed
    assert redirect.host == f"127.0.0.1:{unlisted_server.port}"
    source = out.read_text()
    assert "allow_redirects=False" in source
    assert "Redirects not followed" in source
    assert f"-> 127.0.0.1:{unlisted_server.port} (302)" in source


async def test_redirect_hop_to_an_unlisted_host_stops_the_whole_chain(
    tmp_path, httpserver, unlisted_server
):
    sso = unlisted_server.url_for("/sso")
    httpserver.expect_request("/one").respond_with_data(
        "", status=302, headers={"Location": "/two"}
    )
    httpserver.expect_request("/two").respond_with_data(
        "", status=302, headers={"Location": sso}
    )
    har = _har(
        _entry(
            httpserver.url_for("/one"),
            status=302,
            redirect_url=httpserver.url_for("/two"),
            at=0,
        ),
        _entry(httpserver.url_for("/two"), status=302, redirect_url=sso, at=0.1),
        _entry(sso, at=0.2),
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    # /two is a later hop of /one, so it is neither requested nor emitted
    assert [r.path for r, _ in httpserver.log] == ["/one"]
    assert unlisted_server.log == []
    assert [r.url for r in conversion.requests] == [httpserver.url_for("/one")]


@pytest.mark.parametrize(
    "response_kwargs",
    [
        {"redirect_url": "/new"},  # relative destination in redirectURL
        {"location": "/new"},  # no redirectURL, relative Location header
    ],
    ids=["relative-redirectURL", "relative-Location"],
)
async def test_relative_redirect_is_resolved_and_the_chain_collapses(
    tmp_path, httpserver, response_kwargs
):
    httpserver.expect_request("/old").respond_with_data(
        "", status=302, headers={"Location": "/new"}
    )
    httpserver.expect_request("/new").respond_with_data("ok")
    har = _har(
        _entry(httpserver.url_for("/old"), status=302, at=0, **response_kwargs),
        _entry(httpserver.url_for("/new"), at=0.1),
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    (request,) = conversion.requests
    assert (request.follow_redirects, request.expected_status) == (True, "200")
    assert [r.path for r, _ in httpserver.log] == ["/old", "/new"]
    assert not conversion.journeys[0].not_verified
    assert "not verified" not in out.read_text()


@pytest.mark.parametrize(
    "first_kwargs",
    [
        {"redirect_url": "http://localhost:{port}/two"},  # hop missing
        {},  # no redirectURL and no Location at all
    ],
    ids=["missing-hop", "no-destination"],
)
async def test_unverifiable_redirect_is_followed_and_noted(
    tmp_path, httpserver, first_kwargs
):
    httpserver.expect_request("/one").respond_with_data(
        "", status=302, headers={"Location": "/two"}
    )
    httpserver.expect_request("/two").respond_with_data("ok")
    redirect_url = first_kwargs.get("redirect_url", "").format(port=httpserver.port)
    har = _har(
        _entry(
            httpserver.url_for("/one"), status=302, redirect_url=redirect_url, at=0
        )
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    # followed, so /two is requested even though the HAR never showed it
    assert [r.path for r, _ in httpserver.log] == ["/one", "/two"]
    (request,) = conversion.requests
    assert request.follow_redirects is True
    (noted,) = conversion.journeys[0].not_verified
    assert noted.url == httpserver.url_for("/one")
    source = out.read_text()
    assert "Redirect not verified" in source
    assert "allow_redirects" not in source


async def test_unverifiable_hop_after_a_listed_hop_is_noted(tmp_path, httpserver):
    httpserver.expect_request("/one").respond_with_data(
        "", status=302, headers={"Location": "/two"}
    )
    httpserver.expect_request("/two").respond_with_data(
        "", status=302, headers={"Location": "/three"}
    )
    httpserver.expect_request("/three").respond_with_data("ok")
    har = _har(
        _entry(
            httpserver.url_for("/one"),
            status=302,
            redirect_url=httpserver.url_for("/two"),
            at=0,
        ),
        _entry(
            httpserver.url_for("/two"),
            status=302,
            redirect_url=httpserver.url_for("/three"),
            at=0.1,
        ),
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    assert [r.path for r, _ in httpserver.log] == ["/one", "/two", "/three"]
    assert len(conversion.requests) == 1
    assert len(conversion.journeys[0].not_verified) == 1


async def test_304_with_a_destination_is_not_a_redirect(
    tmp_path, httpserver, unlisted_server
):
    httpserver.expect_request("/cached").respond_with_data("", status=304)
    har = _har(
        _entry(
            httpserver.url_for("/cached"),
            status=304,
            redirect_url=unlisted_server.url_for("/elsewhere"),
            at=0,
        )
    )
    conversion, out = _convert(tmp_path, har, ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    (request,) = conversion.requests
    assert request.follow_redirects is True
    assert request.expected_status == "[200, 304]"
    assert not conversion.journeys[0].not_followed
    assert not conversion.journeys[0].not_verified
    assert unlisted_server.log == []


# -- hostile values: nothing from a HAR may become code --------------------

LINE_BREAKS = {
    "lf": "\n",
    "crlf": "\r\n",
    "cr": "\r",
    "vt": "\x0b",
    "ff": "\x0c",
    "nel": "\x85",
    "line-separator": "\u2028",
    "paragraph-separator": "\u2029",
}
PAYLOAD = "x{}open('pwned', 'w')"
EXPECTED_TOP_LEVEL = (
    ast.Import,
    ast.ImportFrom,
    ast.Assign,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
)


def _hostile(sep):
    return PAYLOAD.format(sep)


def _assert_only_expected_code(out, tmp_path, monkeypatch):
    """The output parses to the usual shapes and importing it runs no payload."""
    tree = ast.parse(out.read_text())
    assert all(isinstance(node, EXPECTED_TOP_LEVEL) for node in tree.body)
    assert "open" not in {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    monkeypatch.chdir(tmp_path)
    _import_journey(out)
    assert not (tmp_path / "pwned").exists()


def _har_with_hostile(where, payload):
    pages = []
    pageref = None
    url = "http://h.test/a"
    cookies = []
    if where == "page_title":
        pages = [{"id": "p1", "title": payload}]
        pageref = "p1"
    first = _entry(url, at=0, pageref=pageref, request_headers=cookies)
    entries = [first]
    if where == "cookie_name":
        first["request"]["headers"].append(
            {"name": "Cookie", "value": f"{payload}=1"}
        )
    if where == "redirect_url":
        entries = [
            _entry(
                f"http://h.test/{payload}",
                status=302,
                redirect_url=f"http://other.test/{payload}",
                at=0,
            )
        ]
    if where == "dropped_host":
        entries.append(_entry(f"http://evil{payload}.test/", at=1))
    if where == "code_values":
        first["request"]["url"] = f"http://h.test/{payload}?q={payload}"
        first["request"]["headers"] += [
            {"name": "X-Note", "value": payload},
            {"name": f"X-{payload}", "value": "v"},
        ]
        first["request"]["method"] = "POST"
        first["request"]["postData"] = {"mimeType": "text/plain", "text": payload}
    return _har(*entries, pages=pages)


@pytest.mark.parametrize("sep", LINE_BREAKS.values(), ids=LINE_BREAKS.keys())
@pytest.mark.parametrize(
    "where",
    ["page_title", "cookie_name", "redirect_url", "dropped_host", "code_values"],
)
def test_hostile_har_values_never_become_code(
    tmp_path, monkeypatch, where, sep
):
    har = _har_with_hostile(where, _hostile(sep))

    _, out = _convert(tmp_path, har, ["h.test"])

    _assert_only_expected_code(out, tmp_path, monkeypatch)


@pytest.mark.parametrize("sep", LINE_BREAKS.values(), ids=LINE_BREAKS.keys())
def test_hostile_source_file_name_never_becomes_code(tmp_path, monkeypatch, sep):
    har_path = tmp_path / f"in{_hostile(sep).replace('/', '_')}.har"
    har_path.write_text(json.dumps(_har(_entry("http://h.test/a"))))
    out = tmp_path / "journey.py"

    har_convert_to_mite(har_path, out, ["h.test"])

    _assert_only_expected_code(out, tmp_path, monkeypatch)


def test_comment_text_is_one_line_per_value(tmp_path):
    har = _har_with_hostile("page_title", "line one\nline two\u2028line three")

    _, out = _convert(tmp_path, har, ["h.test"])

    assert "    # Page 1: line one?line two?line three\n" in out.read_text()


# -- credentials the first version let through ------------------------------


async def test_short_values_under_sensitive_names_are_replaced_in_place(
    tmp_path, httpserver
):
    token = "zq7k"
    har = _har(
        _entry(
            httpserver.url_for(f"/q?session=1&page=1&password={token}"),
            at=0,
            request_headers=[("X-Api-Token", token)],
        ),
        _entry(
            httpserver.url_for("/form"),
            method="POST",
            at=1,
            post_data={
                "mimeType": "application/x-www-form-urlencoded",
                "text": f"user=bob&password={token}&n=1",
            },
        ),
        _entry(
            httpserver.url_for("/json"),
            method="POST",
            at=2,
            post_data={
                "mimeType": "application/json",
                "text": json.dumps({"password": token, "n": "1"}),
            },
        ),
    )
    httpserver.expect_request("/q").respond_with_data("ok")
    httpserver.expect_request("/form", "POST").respond_with_data("ok")
    httpserver.expect_request("/json", "POST").respond_with_data("ok")
    _, out = _convert(tmp_path, har, ["localhost"])
    source = out.read_text()
    # one value is one config key, whichever name it was found under
    ctx, _ = _context({"session": "S", "x_api_token": "T"})

    await _import_journey(out).journey_c0(ctx)

    assert token not in source
    # the short value is replaced where it was found, not elsewhere
    assert "&page=1" in source
    assert '"n": "1"' in source
    query, form, json_ = (r for r, _ in httpserver.log)
    assert dict(query.args) == {"session": "S", "page": "1", "password": "T"}
    assert query.headers["X-Api-Token"] == "T"
    assert form.form.to_dict() == {"user": "bob", "password": "T", "n": "1"}
    assert json.loads(json_.get_data()) == {"password": "T", "n": "1"}


def test_url_userinfo_is_a_secret_and_stays_out_of_reports(tmp_path):
    har = _har(
        _entry("http://alice:s3cretpw@h.test:8080/x", at=0),
        _entry("http://bob:otherpw@other.test/y", at=1),
        _entry(
            "http://h.test:8080/z",
            status=302,
            redirect_url="http://carol:thirdpw@sso.test/in",
            at=2,
        ),
    )

    conversion, out = _convert(tmp_path, har, ["h.test:8080"])

    source = out.read_text()
    for leaked in ["alice", "s3cretpw", "bob", "otherpw", "carol", "thirdpw"]:
        assert leaked not in source
    assert "#   h.test:8080 (2)" in source
    assert "#   other.test (1)" in source
    assert "-> sso.test (302)" in source
    assert "_config(ctx, 'url_user')" in source
    assert "_config(ctx, 'url_password')" in source
    assert "export MITE_CONF_url_password=..." in source
    assert [r.url for r in conversion.requests][0].startswith("http://alice:")


@pytest.mark.parametrize(
    "url,allowed",
    [
        ("http://allowed.test@evil.test/x", False),
        ("http://user:pw@allowed.test/x", True),
        ("http://allowed.test:pw@evil.test/x", False),
    ],
)
def test_userinfo_cannot_pass_for_the_host(url, allowed):
    assert host_allowed(url, ["allowed.test"]) is allowed


@pytest.mark.parametrize(
    "password,raw_body",
    [
        ('he said "hi" \\ done', None),  # quote and backslash, ASCII escapes
        ("caf\u00e9-\u4e2d-pass", None),  # \uXXXX escapes in the text
        ("ctrl\n\t\u2028-pass", None),
        ("a/b-long-enough", '{"user":"bob","password":"a\\/b-long-enough"}'),
        ("na\u00efve-pw", '{"password": "na\u00efve-pw"}'),  # raw non-ASCII
        ("q\"1", None),  # short, with an escape
    ],
    ids=["quote-backslash", "unicode-escape", "control", "escaped-slash",
         "raw-unicode", "short-escaped"],
)
async def test_json_secrets_with_escapes_are_replaced(
    tmp_path, httpserver, password, raw_body
):
    body = raw_body or json.dumps(
        {"user": "bob", "nested": [{"password": password}], "password": password}
    )
    httpserver.expect_request("/login", "POST").respond_with_data("ok")
    har = _har(
        _entry(
            httpserver.url_for("/login"),
            method="POST",
            at=0,
            post_data={"mimeType": "application/json", "text": body},
        )
    )
    _, out = _convert(tmp_path, har, ["localhost"])
    source = out.read_text()
    ctx, _ = _context({"password": password, "password_2": password})

    await _import_journey(out).journey_c0(ctx)

    for spelling in {password, json.dumps(password)[1:-1], json.dumps(password, ensure_ascii=False)[1:-1]}:
        assert spelling not in source
    (request, _) = httpserver.log[0]
    sent = json.loads(request.get_data())
    assert sent["password"] == password
    if raw_body is None:
        assert sent == {
            "user": "bob",
            "nested": [{"password": password}],
            "password": password,
        }


@pytest.mark.parametrize(
    "name,sensitive",
    [
        ("code", True),
        ("Code", True),
        ("key", True),
        ("sig", True),
        ("signature", True),
        ("X-CSRF-Token", True),
        ("csrfmiddlewaretoken", True),
        ("xsrf_cookie", True),
        ("otp", True),
        ("userOtp", True),
        ("code_verifier", True),
        ("api_key", True),
        ("postcode", False),
        ("country_code", False),
        ("keyboard", False),
        ("design", False),
        ("sort_key", False),
        ("page", False),
    ],
)
def test_sensitive_names_match_words_not_substrings(name, sensitive):
    assert is_sensitive_name(name) is sensitive


def test_oauth_code_in_a_redirect_url_is_a_secret(tmp_path):
    code = "ab12"
    har = _har(
        _entry(
            f"http://h.test/cb?code={code}&state=xyz",
            at=0,
            status=302,
            redirect_url="http://other.test/in",
        )
    )

    _, out = _convert(tmp_path, har, ["h.test"])

    source = out.read_text()
    assert f"code={code}" not in source
    assert "state=xyz" in source
    assert "export MITE_CONF_code=..." in source


# -- multipart bodies without a params array --------------------------------


def _multipart(parts, eol="\r\n", boundary="XX"):
    """Raw multipart text: ``parts`` are (header line, value) pairs."""
    text = "".join(
        f"--{boundary}{eol}{header}{eol}{eol}{value}{eol}" for header, value in parts
    )
    return f"{text}--{boundary}--{eol}"


def _form_part(name, filename=None):
    disposition = f'Content-Disposition: form-data; name="{name}"'
    return disposition + (f'; filename="{filename}"' if filename else "")


MULTIPART_MIME = "multipart/form-data; boundary=XX"


def _multipart_har(url, body, mime=MULTIPART_MIME):
    return _har(
        _entry(
            url,
            method="POST",
            at=0,
            post_data={"mimeType": mime, "text": body},
            request_headers=[("Content-Type", mime)] if mime else [],
        )
    )


@pytest.mark.parametrize("eol", ["\r\n", "\n"], ids=["crlf", "lf"])
@pytest.mark.parametrize(
    "name,value",
    [
        ("password", "PWVAL55"),  # shorter than the global floor
        ("otp", "123456"),
        ("api_key", "k-0123456789-long-enough-value"),
        ("csrfToken", "c9"),
    ],
)
def test_sensitive_multipart_part_is_replaced_and_the_rest_stays_literal(
    tmp_path, name, value, eol
):
    body = _multipart(
        [(_form_part("title"), "Hello"), (_form_part(name), value)], eol=eol
    )

    _, out = _convert(tmp_path, _multipart_har("http://h.test/up", body), ["h.test"])

    source = out.read_text()
    assert value not in source
    assert "Hello" in source
    assert f"name=\"{name}\"" in source
    assert f"export MITE_CONF_{name.lower()}=..." in source


@pytest.mark.parametrize(
    "mime",
    [MULTIPART_MIME, 'multipart/form-data; boundary="XX"', "multipart/form-data", ""],
    ids=["boundary", "quoted-boundary", "no-boundary-param", "no-mime"],
)
def test_multipart_boundary_falls_back_to_the_first_line(tmp_path, mime):
    body = _multipart([(_form_part("password"), "PWVAL55")])

    _, out = _convert(tmp_path, _multipart_har("http://h.test/up", body, mime), ["h.test"])

    assert "PWVAL55" not in out.read_text()


@pytest.mark.parametrize(
    "body",
    ["", "no boundary here, password=PWVAL55-long", "--XX\r\nbroken", "--"],
    ids=["empty", "plain-text", "unterminated", "bare-dashes"],
)
def test_text_that_is_not_multipart_is_left_to_the_ordinary_rules(tmp_path, body):
    conversion, out = _convert(
        tmp_path, _multipart_har("http://h.test/up", body, mime=""), ["h.test"]
    )

    ast.parse(out.read_text())
    assert conversion.requests[0].body == body


def test_non_sensitive_and_file_parts_are_not_mangled(tmp_path):
    payload = "PK\x03\x04 binary-ish bytes; name=\"password\""
    body = _multipart(
        [
            (_form_part("title"), "PWVAL55"),
            (_form_part("upload", filename="a.bin"), payload),
        ]
    )

    _, out = _convert(tmp_path, _multipart_har("http://h.test/up", body), ["h.test"])

    source = out.read_text()
    assert repr(body) in source
    assert "MITE_CONF" not in source


@pytest.mark.parametrize("eol", ["\r\n", "\n"], ids=["crlf", "lf"])
async def test_multipart_body_replays_with_the_secret_from_config(
    tmp_path, httpserver, eol
):
    body = _multipart(
        [
            (_form_part("title"), "Hello"),
            (_form_part("password"), "PWVAL55"),
            (_form_part("file", filename="a.txt"), "file text"),
            (_form_part("otp"), "123456"),
        ],
        eol=eol,
    )
    httpserver.expect_request("/up", "POST").respond_with_data("ok")
    _, out = _convert(tmp_path, _multipart_har(httpserver.url_for("/up"), body), ["localhost"])
    ctx, _ = _context({"password": "PWVAL55", "otp": "123456"})

    await _import_journey(out).journey_c0(ctx)

    (request, _) = httpserver.log[0]
    assert "PWVAL55" not in out.read_text()
    assert request.get_data(as_text=True) == body


async def test_multipart_secret_comes_from_config_not_the_recording(
    tmp_path, httpserver
):
    body = _multipart([(_form_part("password"), "PWVAL55")])
    httpserver.expect_request("/up", "POST").respond_with_data("ok")
    _, out = _convert(tmp_path, _multipart_har(httpserver.url_for("/up"), body), ["localhost"])
    ctx, _ = _context({"password": "replayed"})

    await _import_journey(out).journey_c0(ctx)

    sent = httpserver.log[0][0].get_data(as_text=True)
    assert sent == _multipart([(_form_part("password"), "replayed")])


def test_header_says_redaction_is_best_effort_before_the_host_lists(sample_out):
    lines = sample_out.read_text().splitlines()

    assert lines[:6] == [
        "# Generated by `mite convert` from sample.har.",
        "#",
        "# Redaction is best effort: it only works on known field names and",
        "# formats. This file is a starting point to review and edit. Check it",
        "# for credentials before you share or commit it.",
        "#",
    ]
    assert lines[6].startswith("# Kept ")


@pytest.mark.xfail(
    strict=True,
    reason="redaction is best effort, by decision: only quoted multipart "
    "field names are known, so this secret is expected to stay in the output",
)
def test_unquoted_multipart_name_is_a_known_undetected_secret(tmp_path):
    body = "--XX\r\nContent-Disposition: form-data; name=password\r\n\r\nPWVAL55\r\n--XX--\r\n"

    _, out = _convert(tmp_path, _multipart_har("http://h.test/up", body), ["h.test"])

    assert "PWVAL55" not in out.read_text()


# -- malformed input ---------------------------------------------------------


@pytest.mark.parametrize("value", ["not-a-date", "", None, 5, "x\ny"])
def test_invalid_started_date_time_is_a_conversion_error(tmp_path, value):
    entry = _entry("http://h.test/a")
    entry["startedDateTime"] = value
    out = tmp_path / "journey.py"
    har_path = tmp_path / "in.har"
    har_path.write_text(json.dumps(_har(entry)))

    with pytest.raises(HarConversionError) as excinfo:
        har_convert_to_mite(har_path, out, ["h.test"])

    message = str(excinfo.value)
    assert message.startswith("a HAR entry has an invalid startedDateTime")
    assert message.endswith("nothing was written")
    assert "\n" not in message
    assert not out.exists()


def test_missing_started_date_time_is_a_conversion_error(tmp_path):
    entry = _entry("http://h.test/a")
    del entry["startedDateTime"]

    with pytest.raises(HarConversionError, match="invalid startedDateTime None"):
        _convert(tmp_path, _har(entry), ["h.test"])


def test_skipped_method_warning_has_no_control_characters(tmp_path, caplog):
    har = _har(
        _entry("http://h.test/a\u2028x", method="BAD\r\nMETHOD", at=0),
        _entry("http://h.test/ok", at=1),
    )

    with caplog.at_level("WARNING", logger="mite_convert.har"):
        conversion, _ = _convert(tmp_path, har, ["h.test"])

    (message,) = [r.getMessage() for r in caplog.records if "Skipping" in r.getMessage()]
    assert message == "Skipping unsupported method BAD??METHOD http://h.test/a?x"
    assert len(conversion.requests) == 1


# -- redirect hops are matched on evidence -----------------------------------


def test_unrelated_request_to_the_destination_does_not_verify_a_chain(tmp_path):
    har = _har(
        _entry("http://h.test/start", status=302, redirect_url="/finish", at=0),
        _entry("http://h.test/finish", status=200, at=0.05),  # unrelated
        _entry("http://h.test/finish", status=500, at=0.1),  # the real hop
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    start, *others = conversion.requests
    # neither status can be claimed: the redirect is followed and noted
    assert start.expected_status == UNVERIFIED_EXPECTED_STATUS
    assert start.follow_redirects is True
    assert len(conversion.journeys[0].not_verified) == 1
    # and neither candidate was swallowed into the chain
    assert [r.expected_status for r in others] == ["200", "500"]


def test_repeated_destination_url_makes_the_redirect_unverified(tmp_path):
    har = _har(
        _entry("http://h.test/old", status=301, redirect_url="/new", at=0),
        _entry("http://h.test/new", at=0.003),
        _entry("http://h.test/new", status=500, at=0.5),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    old, first, second = conversion.requests
    # with two later /new entries the HAR can't say which was the hop
    assert old.expected_status == UNVERIFIED_EXPECTED_STATUS
    assert len(conversion.journeys[0].not_verified) == 1
    assert (first.expected_status, second.expected_status) == ("200", "500")


def test_unrelated_request_that_is_the_only_later_match_is_the_hop(tmp_path):
    # The rule is by URL count, not timing: the single later /finish is taken
    # as the hop, whatever else the page did. An earlier /finish is ignored.
    har = _har(
        _entry("http://h.test/finish", status=200, at=0),
        _entry("http://h.test/start", status=302, redirect_url="/finish", at=1),
        _entry("http://h.test/finish", status=404, at=1.2),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    _, start = conversion.requests
    assert start.expected_status == "404"
    assert not conversion.journeys[0].not_verified


def test_slow_hop_with_an_unrelated_request_nearby_is_unverified(tmp_path):
    har = _har(
        _entry("http://h.test/start", status=302, redirect_url="/finish", at=0),
        _entry("http://h.test/finish", status=200, at=0.001),  # unrelated
        _entry("http://h.test/finish", status=500, at=0.5),  # the real hop
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert conversion.requests[0].expected_status == UNVERIFIED_EXPECTED_STATUS


def test_every_destination_host_is_checked_even_when_the_hop_is_ambiguous(
    tmp_path,
):
    har = _har(
        _entry("http://h.test/a", status=302, redirect_url="http://x.test/b", at=0),
        _entry("http://x.test/b", at=0.1),
        _entry("http://x.test/b", at=0.2),
    )

    conversion, _ = _convert(tmp_path, har, ["h.test"])

    assert conversion.requests[0].follow_redirects is False
    assert conversion.journeys[0].not_followed[0].host == "x.test"


@pytest.mark.parametrize(
    "hops,evil_last",
    [
        (MAX_REDIRECT_HOPS + 2, True),  # 21 allowed hops, then evil
        (MAX_REDIRECT_HOPS + 5, False),  # 25 hops that all stay allowed
    ],
    ids=["allowed-then-unlisted", "all-allowed"],
)
async def test_chain_over_the_hop_cap_is_never_followed(
    tmp_path, httpserver, unlisted_server, hops, evil_last
):
    evil = unlisted_server.url_for("/end")
    entries = [
        _entry(
            httpserver.url_for(f"/h{i}"),
            status=302,
            redirect_url=(
                httpserver.url_for(f"/h{i + 1}")
                if i < hops - 1
                else (evil if evil_last else httpserver.url_for("/end"))
            ),
            at=i,
        )
        for i in range(hops)
    ]
    # every hop answers with a redirect to a harmless page on the same server
    httpserver.expect_request(re.compile(r"/h\d+")).respond_with_data(
        "", status=302, headers={"Location": "/x"}
    )
    httpserver.expect_request("/x").respond_with_data("ok")
    conversion, out = _convert(tmp_path, _har(*entries), ["localhost"])
    ctx, _ = _context()

    await _import_journey(out).journey_c0(ctx)

    first = conversion.requests[0]
    assert first.follow_redirects is False
    assert first.expected_status == "302"
    # entries past the cap that the walk never reached are later requests of
    # their own, each checked on its own; the first is the over-cap chain
    redirect = conversion.journeys[0].not_followed[0]
    assert redirect.url == httpserver.url_for("/h0")
    assert redirect.host == f"(chain over {MAX_REDIRECT_HOPS} hops)"
    assert f"-> (chain over {MAX_REDIRECT_HOPS} hops) (302)" in out.read_text()
    # the first request was sent once without following; nothing reached the
    # unlisted listener, whatever the later entries did
    assert [r.path for r, _ in httpserver.log].count("/h0") == 1
    assert "/h1" not in [r.path for r, _ in httpserver.log]
    assert unlisted_server.log == []


def test_chain_ending_at_an_unlisted_host_within_the_cap_names_that_host(
    tmp_path,
):
    hops = MAX_REDIRECT_HOPS
    entries = [
        _entry(
            f"http://h.test/h{i}",
            status=302,
            redirect_url=(
                f"http://h.test/h{i + 1}" if i < hops - 1 else "http://evil.test/x"
            ),
            at=i,
        )
        for i in range(hops)
    ]

    conversion, _ = _convert(tmp_path, _har(*entries), ["h.test"])

    assert conversion.requests[0].follow_redirects is False
    assert conversion.journeys[0].not_followed[0].host == "evil.test"


# -- cookies on redirect hops ------------------------------------------------


def test_cookies_on_a_followed_redirect_hop_are_checked_too(tmp_path):
    har = _har(
        _entry(
            "http://h.test/one",
            status=302,
            redirect_url="http://h.test/two",
            at=0,
            set_cookies=["fresh"],
        ),
        _entry(
            "http://h.test/two",
            at=0.1,
            request_headers=[("Cookie", "fresh=1; stale=2")],
        ),
    )

    conversion, out = _convert(tmp_path, har, ["h.test"])

    # fresh was set by the first response, stale by nothing in the recording
    assert conversion.journeys[0].initial_cookies == ["stale"]
    assert "stale" in out.read_text()


# -- writing the file --------------------------------------------------------


def test_failed_write_leaves_no_destination_file(tmp_path, monkeypatch):
    class FullDisk:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def write(self, text):
            raise OSError(28, "No space left on device")

    def fake_fdopen(fd, *args, **kwargs):
        os.close(fd)
        return FullDisk()

    monkeypatch.setattr(os, "fdopen", fake_fdopen)
    out = tmp_path / "journey.py"

    with pytest.raises(HarConversionError) as excinfo:
        har_convert_to_mite(SAMPLE_DIR / "sample.har", out, SAMPLE_HOSTS)

    assert str(excinfo.value) == (
        f"could not write {out}: No space left on device; nothing was written"
    )
    assert not out.exists()
    assert list(tmp_path.iterdir()) == []


def test_missing_destination_directory_is_a_conversion_error(tmp_path):
    out = tmp_path / "no-such-dir" / "journey.py"

    with pytest.raises(HarConversionError) as excinfo:
        har_convert_to_mite(SAMPLE_DIR / "sample.har", out, SAMPLE_HOSTS)

    assert str(excinfo.value) == (
        f"could not write {out}: No such file or directory; nothing was written"
    )
    assert not out.parent.exists()


def test_refused_overwrite_leaves_the_existing_file_alone(tmp_path, sample_out):
    with pytest.raises(HarConversionError, match="already exists"):
        har_convert_to_mite(SAMPLE_DIR / "sample.har", sample_out, SAMPLE_HOSTS)

    assert [p.name for p in tmp_path.iterdir()] == ["journey.py"]


def test_email_search_is_linear_on_long_runs():
    def seconds(text):
        # best of three so one scheduler hiccup cannot fake a slowdown
        def once():
            start = time.perf_counter()
            EMAIL_RE.findall(text)
            return time.perf_counter() - start

        return min(once() for _ in range(3))

    n = 50_000
    for suffix in ["", "@"]:
        small = seconds("A" * n + suffix)
        large = seconds("A" * 2 * n + suffix)
        # quadratic growth would give about 4x and take seconds
        assert large < 3.5 * small + 0.05
        assert large < 1.0


# -- package isolation -------------------------------------------------------


def test_mite_convert_has_no_module_level_browser_imports():
    package = Path(__file__).parent.parent.parent / "mite_convert"
    heavy = {"playwright", "bs4"}

    for path in package.glob("*.py"):
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.Import):
                roots = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                roots = {(node.module or "").split(".")[0]}
            else:
                continue
            assert not roots & heavy, f"{path.name}: {roots & heavy}"


def test_init_has_no_imports():
    init = Path(__file__).parent.parent.parent / "mite_convert" / "__init__.py"

    tree = ast.parse(init.read_text())

    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
