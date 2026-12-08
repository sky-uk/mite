# Changelog

All notable changes to this project are documented here. Format is loosely
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

<!--
Working section for the mite-v4-major-release merge. Entries are grouped
by source branch, in merge order, so a later branch's revert of an earlier
branch's change is visible instead of silently landing twice. Before
tagging 4.0.0: walk the branches in order, drop any entry that a later
branch undoes, flatten what's left into the standard Breaking
changes/Added/Changed/Fixed/Removed sections (see the 3.0.0 entry below
for the target shape), and delete the branch headings and this comment.
-->

#### feature/packaging-4.0.0

<!-- merged: feature/packaging-4.0.0 -->

##### Breaking changes

- **Core-only install.** `pip install mite` now installs only the core
  framework. Integrations must be installed via their extra (`http`,
  `kafka`, `amqp`, `websocket`, `finagle`, `selenium`, `selenium_wire`,
  `s3`, `db`, `browser`). See `pyproject.toml` for exact versions.
  `pip install 'mite[all]'` reproduces the old default install.
- **`otel` extra** now also includes `mite[http]`.
- **Minimum Python raised to 3.11** (`aio_pika` requires it).
- **`http` extra bumped to `httpperf==1.0rc10`**, which ships prebuilt
  wheels for macOS in addition to Linux.

##### Added

- `nanomsg` extra (previously a core dependency).
- CI check that a core-only install still works
  (`cd-scripts/checkCoreInstall.sh`).

##### Removed

- The `FutureWarning`s added in 2.12.0 announcing this release.

##### Migration

Change `mite` to `mite[all]` in your requirements to keep every integration.
No other changes needed.

#### stats-isolation-fix

<!-- merged: stats-isolation-fix -->

##### Fixed

- Each `Stats()` instance now deep-copies its stat objects instead of
  sharing the module-level `STATS` lists. Running more than one instance
  (e.g. `--influxdb=2`) double-counted messages and let one instance's
  `dump()` clear another's pending data.

#### stats-influx-close-flush

<!-- merged: stats-influx-close-flush -->

##### Fixed

- `InfluxDBProcessor.close()` now flushes pending stats before closing the
  connection, instead of discarding them.
- `InfluxHistogram`'s `bin_counts` factory now captures the bin count
  instead of closing over `self.bins`, matching `mite.stats.Histogram`.

#### feature/stats-pipeline-4.0

<!-- merged: feature/stats-pipeline-4.0 -->

One stats pipeline for every run mode, with any number of stats outputs,
and a core that no longer imports or names any plugin.

##### Replaces earlier entries

- feature/packaging-4.0.0: "`otel` extra now also includes `mite[http]`".
  It no longer does; see `mite_http.otel` below.
- stats-isolation-fix: the per-`Stats()` deep copy. Stat definitions are
  now immutable and each aggregator keeps its own values (below).
- stats-influx-close-flush: `InfluxDBProcessor` and `InfluxHistogram` are
  removed. `Aggregator.close()` sends the final partial dump to every
  output instead.

##### Breaking changes

- **Stats outputs are URLs.** `--stats-output=URL`, repeated once per output,
  replaces `--influxdb=N`, `--include-buckets` and `--web-address`, on
  `mite scenario test`, `mite journey test` and the new `mite exporter`:
  - `prometheus://[HOST][:PORT]` (default `127.0.0.1:9301`)
  - `influxdb1://HOST[:PORT]/DATABASE[/RETENTION_POLICY]`
  - `influxdb2://HOST[:PORT]/ORG/BUCKET`
  - `influxdb3://HOST[:PORT]/DATABASE`
  - query parameters `tls=true`, `buckets=true`, `token_env` (v2, v3),
    `username_env` / `password_env` (v1)

  Credentials are read from environment variables named by the `*_env`
  parameters (defaults `INFLUXDB_TOKEN`, `INFLUXDB_USERNAME`,
  `INFLUXDB_PASSWORD`). A URL containing credentials is rejected, with them
  masked in the error. `INFLUXDB_HOST`, `_VERSION`, `_DATABASE`, `_BUCKET`,
  `_ORG`, `_RETENTION_POLICY`, `_INCLUDE_BUCKETS` and their `_2`, `_3`, ...
  forms are no longer read.
- **`mite exporter`** replaces `mite prometheus_exporter` and
  `mite influxdb_exporter`.
- **`mite influxdb init URL...`** takes the same URLs as `--stats-output`.
- **Stat definitions are immutable.** `Counter`, `Accumulator`, `Gauge` and
  `Histogram` keep their constructor arguments, so plugins that build stats
  with them need no changes. The running values move to `StatAggregation`
  objects (`CounterAggregation`, ...) that each aggregator creates, so
  `process()`, `dump()`, `metrics`, `bin_counts`, `sums` and `total_counts`
  are no longer on the definitions. `Histogram.bins` is a sorted tuple.
- **`mite.stats.Stats` is now `Aggregator`**, taking a list of senders
  (anything with `send(dump)` and `close()`): `Aggregator([sender])`.
- **`mite.logoutput.HttpStatsOutput` is now `RequestStatsOutput`** (the
  default `--message-processors` is updated; its log lines read
  `Request Stats`). It counts the request message types plugins register.
- **Core mite no longer imports or names any plugin, including `mite_http`.**
  `test/test_core_isolation.py` checks this. As a result:
  - `mite_http_traced` moves from `mite.otel` to `mite_http.otel`, and the
    `otel` extra no longer installs `mite[http]` (install
    `mite[http,otel]`).
  - `mite har` is provided by `mite_browser` (`mite_browser.har_to_mite`),
    and needs the `browser` extra; `jinja2` moves to that extra (flask
    still installs it).
  - `FinagleStatsOutput` moves to `mite_finagle.logoutput`.
  - `mite.stats.DEFAULT_EXCLUDED_PROCESSORS` is replaced by the
    `mite_stats_opt_in` entry point group.
  - `mite_selenium.stats.build_metrics` and `mite_playwright.stats.build_metrics`
    take the message type explicitly:
    `build_metrics(metrics, name, message_type, labels)`.
- Removed `mite.influxdb_processor`, `mite.web` (now `mite.stats_outputs`),
  and the `packaging` dependency.

##### Added

- Entry point groups for plugins, none of which need changes to core:
  `mite_stats_outputs` (stats outputs by URL scheme),
  `mite_benchmark_requests` (message types the benchmark counts as
  requests; `mite_http` and `mite_selenium` register theirs),
  `mite_stats_opt_in` (stats loaded only when named in
  `--stats-include-processors`; `mite_http_extended` moves there) and
  `mite_commands` (new `mite` commands, listed by `mite --help`).
- Custom stat types: subclass `Stat` and `StatAggregation`.
- Message type names: core types (`ERROR`, `EXCEPTION`, `ERRORS`) in
  `mite.message_types`, and each plugin's own in its `message_types` module
  (`mite_http.message_types.HTTP_METRICS`,
  `mite_playwright.message_types.PLAYWRIGHT_PAGE_LOAD_METRICS`, ...), used by the code that
  sends them, the stats that match them and the benchmark.
- `close()` on the zmq and nanomsg `Sender`s. The zmq one waits at most 1s
  for queued messages to reach a peer, instead of zmq's default of forever.
- `mite influxdb init` takes `--stats-include-processors` and
  `--stats-exclude-processors`, to initialise only the stats a test uses.
- `mite.otel.traced_journey`, for plugins' traced journey decorators.
  `mite.otel` also exports `trace_journey` and `trace_transaction`, as the
  docs already showed.
- Several `prometheus://` outputs in one process, on different ports.
- `docs/plugins/writing.md`, a guide for plugin authors.

##### Changed

- `mite ... test` runs one aggregator for all its stats outputs, instead of
  one per InfluxDB instance.
- Prometheus prints counters as integers throughout (a label combination
  first seen after the first dump used to print as `1.0`).
- A bad `--stats-output`, or one whose plugin can't be imported, is a
  one-line `mite: ...` error rather than a traceback.
- Plugins whose optional dependencies aren't installed (e.g. `mite_playwright`
  without `mite[playwright]`) are skipped with a single INFO line, instead of
  a warning per plugin on every stats load and every `mite ... test` run.
  Naming one in `--stats-include-processors` still warns, as does a plugin
  that fails to import for another reason.

- The benchmark counts `mite_playwright` page loads (and network resources a
  journey sends) as requests, as it does `mite_selenium`'s. Their
  `total_time` is the page's main document only, from request to last byte;
  see "What counts as a request" in `docs/benchmark.rst`, which also explains
  how requests from different plugins are combined.
- The docker-compose service is renamed from `prometheus_exporter` to
  `exporter` (`docker/docker_compose.yml`), and runs
  `mite exporter --stats-output=prometheus://0.0.0.0:9301`;
  `prometheus/prometheus_config_docker.yml` scrapes `exporter:9301`.

##### Fixed

- Stats gathered since the last dump were lost when `mite stats` or
  `mite exporter` stopped. They now exit cleanly on SIGINT and SIGTERM
  (which Kubernetes sends), sending their final dump; before, they hung on
  SIGINT and lost it on SIGTERM.
- The benchmark's percentiles (`--report`, `--benchmark-percentiles`) could
  exceed the slowest response (`statistics.quantiles`' exclusive method);
  they now interpolate between the nearest responses, as the console does.
- `mite ... test` without `RequestStatsOutput` in `--message-processors`
  ran to the end and then crashed; it now stops before starting, with a
  clear message.
- A request message without a `total_time` (which `mite_selenium` sends when
  the browser has paint but no navigation timings) raised a `KeyError` in the
  benchmark, and in `mite ... test` that surfaced in the journey as an
  exception. It's now not counted, logged once at DEBUG.
- `mite influxdb init` includes custom stat types, and a stat with an
  unknown dump type is skipped with an error instead of crashing the output.

##### Migration

| Before | After |
|---|---|
| `mite prometheus_exporter --web-address=0.0.0.0:9301` | `mite exporter --stats-output=prometheus://0.0.0.0:9301` |
| `mite influxdb_exporter` with `INFLUXDB_*` | `mite exporter --stats-output=influxdb3://HOST:PORT/DATABASE` (or `influxdb1://`, `influxdb2://`) |
| `--influxdb=2` with `INFLUXDB_*` and `INFLUXDB_*_2` | one `--stats-output` per server, e.g. `...?token_env=INFLUXDB_TOKEN_2` for the second |
| `--include-buckets` | `?buckets=true` on the InfluxDB URL |
| `mite influxdb init --influxdb=2` | `mite influxdb init URL URL` |
| `Stats(sender=s.send)` | `Aggregator([s])` |
| `stat.process(msg)` / `stat.dump()` | `a = stat.aggregation_class(stat)`, then `a.process(msg)` / `a.dump()` |
| `from mite.otel import mite_http_traced` | `from mite_http.otel import mite_http_traced` |
| `--message-processors=...mite.logoutput:HttpStatsOutput...` | `--message-processors=...mite.logoutput:RequestStatsOutput...` |
| `--message-processors=mite.logoutput:FinagleStatsOutput` | `--message-processors=mite_finagle.logoutput:FinagleStatsOutput` |
| a plugin name in `DEFAULT_EXCLUDED_PROCESSORS` | register it under `[project.entry-points.mite_stats_opt_in]` |
| Prometheus scraping the compose service `prometheus_exporter:9301` | `exporter:9301` |
| `build_metrics(metrics, "selenium_page_load", labels)` | `build_metrics(metrics, "selenium_page_load", SELENIUM_PAGE_LOAD_METRICS, labels)` (likewise for `mite_playwright`) |

#### mite-converter-updates

<!-- merged: mite-converter-updates -->

##### Replaces earlier entries

- feature/stats-pipeline-4.0: "`mite har` is provided by `mite_browser`".
  The command is now `mite convert --from=har --to=http`, still provided by
  `mite_browser`.

##### Breaking changes

- **`mite har` is replaced by `mite convert --from=har --to=http`.** The
  arguments and options are the same:
  `mite convert --from=har --to=http journey.har my_journey.py --host=...`.
  The `mite_commands` entry point is now `convert`, not `har`. More
  `--from`/`--to` pairs can register under the same command.
- **The generated journey uses `mite_http`** (`@mite_http`, `ctx.http`)
  instead of `mite_browser`. Behaviour and metrics are unchanged; journeys
  generated earlier keep working. If you edited a generated journey to use
  `Page` features, keep the `mite_browser` decorator in that file.

##### Added

- Playwright-recorded HARs (`test/har/playwright_sample.har`): a main-frame
  document request after the first one in the same `pageref` (HARs that
  record `_frameref`) starts a new `Page N`, so a tab that visits several
  URLs no longer collapses into `Page 1`. Redirect targets and sub-frame
  documents don't start a page. HARs without `_frameref`, such as Chrome's,
  are never split.
- `mite_playwright.expect`, which accepts wrapped locators and pages, and
  `mite_playwright.unwrap`.
- `playwright_paint_timeout` config key (seconds, default 0.5, 0 never waits)
  bounds how long `mite_playwright` waits for paint entries after a
  navigation.
- `hatch run test-playwright:test` runs `test/test_mite_playwright.py` in an
  environment with `playwright` installed. The default `test` environment
  does not install it, so that module is skipped there (installing it
  changes what `test_benchmark_stats.py` sees). Tests marked `playwright`
  run a real browser: they additionally need `playwright install chromium`
  and `MITE_TEST_PLAYWRIGHT=1`.

##### Fixed

- `mite_playwright` no longer wraps Playwright's synchronous methods
  (`locator`, `get_by_role`, `frame_locator`, `on`, ...) as coroutines, so
  locator chains from `playwright codegen` run unchanged. Context managers
  such as `async with page.expect_popup()` work through the wrapper, and
  wrapped objects passed as arguments are unwrapped.
- `mite_playwright` no longer sleeps a fixed 500 ms after every navigation.
  It polls until first contentful paint exists, up to
  `playwright_paint_timeout`, and keeps any first paint seen meanwhile.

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

## [2.12.0] - 2026-10-27

Non-breaking prep for the dependency slim above.

### Added

- Install extras for every optional integration (no-ops until 4.0.0).
- `FutureWarning`s announcing which extra each integration will need.
- Missing `mite_playwright` stats entry point.

### Changed

- Heavy third-party imports deferred to first use instead of module load.
- `packaging` declared as a direct dependency.

### Fixed

- Dockerfile zlib version bumped (security).

## [2.11.0] - 2026-10-19

### Added

- InfluxDB exporter.

### Changed

- Release pipeline hardened: pinned toolchain, credentials no longer
  written to disk, fixed a duplicate tag-push.

## [2.10.0] - 2026-09-21

### Changed

- Migrated to Python 3.12 and `uv` for the dev/CI environment.

### Known issue, fixed in 3.0.0

Added `aio_pika>=10.0`, which requires Python 3.11+, without noticing
`requires-python` still advertised 3.10 support. `pip install mite` was
unsatisfiable on 3.10 from here through 2.12.0.
