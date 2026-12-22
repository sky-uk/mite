# Changelog

## 3.2.0

### Added
- `mite.datapools.DataPool`, an abstract base class that defines the
  datapool interface with the methods `checkout` and `checkin`. Core, S3 and
  DB datapools inherit from it. Inheriting is optional for custom datapools.
- `mite.datapools.UnexpectedDataPoolExhausted`, an `Exception` that Mite
  does not catch.

### Changed
- `RecyclableIterableDataPool`, `S3RecyclableIterableDataPool` and
  `DBRecyclableIterableDataPool` raise `UnexpectedDataPoolExhausted` when
  every item is checked out. The core and S3 pools previously raised a plain
  `Exception`. The DB pool raised `DataPoolExhausted`, which silently removed
  the scenario.
- The scenario removal log lines now name the scenario's journey, say the
  scenario was removed from the active scenarios and give the cause. The two
  `All scenarios` lines become `No active scenarios left.`.

### Fixed
- `mite.test.run_single_journey` passes `config` to the datapool's
  `checkout`, so it works with the core datapools.

## 3.1.1

### Changed
- `mite/controller.py`, `mite/stats.py`, `mite/web/influxdb.py`,
  `mite/web/prometheus.py` and `mite/zmq.py` drop f-string formatting and
  other expensive calls from their hot paths (#351).
- The Dockerfile has a build stage (compiles wheels for `mite[all]`) and a
  runtime stage (installs those wheels with `--no-index`, without the build
  toolchain). The container runs as a non-root `mite` user (#361).
- `Dockerfile`, `docker_compose.yml`, `docker_compose_monitoring.yml` and
  `prometheus/Dockerfile` moved into `docker/`. `grafana/Dockerfile` and
  `prometheus/Dockerfile` are renamed `docker/grafana.Dockerfile` and
  `docker/prometheus.Dockerfile`. `docs/prometheus.rst`, `local/Makefile` and
  `local/run_mite.sh` point at the new paths. `.dockerignore` updated for the
  new layout (#361).

### Removed
- The committed `grafana_dashboard_template.json` (#361).

## 3.1.0

### Added
- **Benchmark interface V2**: benchmark results are now split and reported per
  journey name, with a reworked summary table and pass/fail indicators (#343).
- `mite_browser.Browser.put`, `.delete` and `.head` (#360).
- `mite_http.checks.check_status_code` and `UnexpectedResponseCodeError`; the
  check now raises `MiteError` instead of using `assert` (#360).

### Changed
- `mite har` now keeps every request to the hosts given with `--host`
  (repeatable, globs allowed), instead of only requests whose URL matched a
  page title; without `--host` it lists the recording's hosts and writes
  nothing. Static assets and CORS preflights are dropped unless
  `--include-static` is given (#360).
- `mite har` replaces tokens, `Authorization` headers, passwords and email
  addresses with config lookups (`MITE_CONF_`), and generates a `scenario()`
  sized from a `TARGET_TPS` setting. See `docs/har.md` (#360).
- Generated journeys import checks from `mite_http.checks` (the previous
  `.utils` import was missing), support `PUT`, `DELETE` and `HEAD`, replay
  recorded bodies byte-for-byte, escape URLs and headers, and drop
  `Content-Length` and HTTP/2 pseudo-headers (#360).
- `mite har` paces requests with `ensure_fixed_separation` instead of `sleep`;
  each recorded gap now applies after its own request instead of one request
  late, and keeps millisecond precision including response time (#360).
- `mite har` collapses `301`, `303`, `307` and `308` redirects like `302`,
  since the HTTP client follows them (#360).
- Bumped `werkzeug` from 3.1.3 to 3.1.9 (#333).

### Fixed
- A recorded `304` now expects exactly `200` or `304` (#360).
- `mite har --sleep-time=0` now uses the recorded gaps; the value used to stay
  a string and never matched `0` (#360).
- `mite har` no longer drops the request that follows a collapsed redirect
  (#360).
- CI Jenkins agent updated (#350).

## 3.0.2

### Fixed
- Rolled out `httpperf` rc10 and fixed bugs running `mite` on Mac (#348).
- Release job upgraded to Python 3.14 (#349).

## 3.0.1

### Fixed
- Removed the upper version bound that was left over from the old `acurl`
  dependency (#347).

## 3.0.0

### Breaking changes
- **HTTP client replaced.** mite's vendored Cython fork of acurl (published as
  `acurl` ≤ 1.2.1) is removed. `mite_http` now uses
  [httpperf](https://github.com/tonysimpson/httpperf) (`httpperf==1.0rc10`),
  which runs libcurl on its own thread. Response timings are no longer inflated
  when the runner's event loop is busy.
- **`method` label** on `mite_http_response_total` is now `GET` (was `b'GET'`).
- **`start_time`** in `http_metrics` is a float (was whole seconds);
  `download_size` is an int (was a float).
- **Errors** are `httpperf.RequestError` (`httpperf.Timeout` for timeouts), with
  curl's detailed messages. `mite_http.AcurlError` remains as an alias.
- **Response headers** (`resp.headers`) are read-only and decoded as latin-1;
  `resp.text` of JSON responses without a charset is decoded as UTF-8.
- References to "mite 3.0" in deprecation warnings and docs now say mite 4.0.

### Compatibility kept (`mite_http/compat.py`)
Journeys written for the old fork work unchanged:
- `cert=(key, cert)` order, header lists of pairs, and `Cookie` objects in
  `cookies=` are translated.
- `str`/`bytes` `data=` still gets `Content-Type: application/x-www-form-urlencoded`
  unless one is set.
- `json=` bodies are byte-for-byte the same as before (encoded with ujson).
- `head()` follows redirects by default.
- `resp.cookies` is the session's cookie jar; `resp.request.to_curl()` and
  `mite_http.to_curl(resp)` reproduce a request, including jar cookies.
- `create_http_cookie(ctx, domain, name, value)` builds an `httpperf.Cookie`.

### Added
- **Connection settings** through mite config (`MITE_CONF_http_*`): connection
  pooling (`http_connections`), TLS session reuse (`http_tls`), HTTP version
  (default HTTP/2 with fallback to HTTP/1.1), connection limits, idle/age
  timeouts, request and connect timeouts, and `http_verify`. Defaults match
  the old fork's behaviour. See `docs/plugins/http.md`.
- **New `http_metrics` fields:** `upload_size`, `queue_time`, `client_lag`,
  `posttransfer_time`, `http_version`.
- **`mite_http_extended` stats processor** (opt-in): histograms for DNS,
  connect, TLS, pre/post-transfer and first-byte times, connection queue time,
  client lag, and download/upload sizes. Off by default; enable by naming it
  in `--stats-include-processors`.
- **Opt-in stats processors:** processors listed in
  `mite.stats.DEFAULT_EXCLUDED_PROCESSORS` load only when named in
  `--stats-include-processors`.
- **OpenTelemetry HTTP spans** now work in traced journeys (previously the
  patch silently failed). Spans cover `request()` too and include TLS,
  pre/post-transfer, queue and client-lag timings, body sizes, protocol
  version and peer address. Trace headers are injected into a copy of the
  caller's headers.

### Fixed
- The `mite_http` session is closed when a journey raises.
- Non-UTF-8 response headers no longer raise `UnicodeDecodeError`, and reading
  `redirect_url` on a non-redirect no longer crashes.
- `mite_browser`'s `erase_session_cookies()` and `get_cookie_list()` now work.

### Removed
- The `acurl/` package, its build, test and release jobs (`acurl-ci`, wheel
  builds, PyPI version check), Cython, and `cd-scripts/cdBuild-old.sh`.
- `mite_dns_time` (never registered); replaced by
  `mite_http_dns_time_seconds` in `mite_http_extended`.
