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

#### har-converter-upgrade

##### Breaking changes

- **`mite convert` replaces `mite har`.** It takes one or more HAR files
  and writes one `mite_http` journey per HAR (`@mite_http`, `ctx.http`)
  plus a `scenario()`, instead of `mite_browser` code. `--allow-host` is
  required; without it the hosts in the recording are listed. Values
  under credential-like names become `MITE_CONF_*` config lookups. The
  output is a starting point to review and edit. See `docs/convert.md`.

##### Added

- **`mite convert codegen.py journey.py`** converts a Playwright codegen
  script (`--target python-async`) into a `mite_playwright` journey with one
  transaction per `goto()`. The script is parsed, not run. See
  `docs/convert.md`.
- **`playwright` extra** installs the Playwright Python package. It is not
  part of `all`; run `playwright install chromium` afterwards.

##### Fixed

- **`mite_playwright`** no longer turns Playwright's synchronous methods
  (`page.locator`, `get_by_role`, ...) into coroutines, so locator chains
  and `expect_*` context managers from codegen scripts work. Import
  `expect` from `mite_playwright` instead of `playwright.async_api`:
  Playwright's own `expect` rejects the wrapped page and locators.
- **`mite_playwright`** no longer sleeps a fixed 500 ms after every
  `goto()` before reading paint metrics. It waits until the metrics are
  available, up to 500 ms.
- **`mite_playwright`** `js_onload_time` and `time_to_interactive` were
  always NaN; they now measure from the start of the navigation.
- **`check_status_code`** no longer crashes a run with `TypeError: can not
  serialize 'Headers' object` when a `mite_http` response has an
  unexpected status; it reports the error.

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

#### feature/benchmark-extension-4.0

<!-- merged: feature/benchmark-extension-4.0 -->

Test suites can change how the benchmark counts response times, as a
supported extension rather than by overriding `process_message`.

##### Added

- `RequestStatsOutput.response_time(message)`: the seconds the benchmark
  counts for a request message, or `None` not to count it (by default its
  `total_time`). Override it in a subclass, and use the subclass in
  `--message-processors` in place of `RequestStatsOutput`, to count
  something else, e.g. to leave out a delay a test's stubs add on purpose.
  The report, thresholds and console output use it. See "Adjusting
  response times" in `docs/benchmark.rst`.

##### Changed

- `mite ... test` exits before starting if `--message-processors` has more
  than one `RequestStatsOutput` (or subclass), naming them; it said one
  was missing. With none, the message says a subclass will do.

##### Migration

| 3.x | 4.0 |
|---|---|
| a subclass of `mite.logoutput:HttpStatsOutput` overriding `process_message` to change `total_time` | a subclass of `mite.logoutput:RequestStatsOutput` overriding `response_time` (overriding `process_message` still works, but must copy the message) |

#### feature/cli-rework-4.0

<!-- merged: feature/cli-rework-4.0 -->

Fewer options, each doing more, and help for each command.

##### Replaces earlier entries

- feature/stats-pipeline-4.0: `--stats-include-processors` (including on
  `mite influxdb init`) is now `--stats-processors`, and
  `--stats-exclude-processors` is removed.
- feature/stats-pipeline-4.0: the `--benchmark-percentiles` spec form,
  `--report` and the `--*-threshold` options are now `--benchmark`; spec
  dicts use `"p90"`-style keys and `"errors"` instead of integer keys and
  `"max_errors_threshold"`.
- feature/benchmark-extension-4.0: a `RequestStatsOutput` subclass that
  adjusts response times is given with `--processor`, where it replaces
  the built-in, rather than in `--message-processors`.
- feature/stats-pipeline-4.0: `--message-processors` (and its
  `mite_finagle.logoutput:FinagleStatsOutput` and `RequestStatsOutput`
  entries) is replaced by `--processor`, which adds to the test commands'
  built-in processors; `RequestStatsOutput` is always one of them.

##### Breaking changes

- **`--benchmark`** replaces `--report`, `--benchmark-percentiles`,
  `--max-errors-threshold`, `--max-response-time-threshold`,
  `--mean-response-time-threshold`,
  `--standard-deviation-response-time-threshold` and
  `--standard-deviation-req-sec-threshold`. It takes one dict of settings,
  as inline JSON, a `.json` file or a `module:attribute` spec, and prints
  the report:
  - keys `p1`-`p99`, `mean`, `max`, `stdev` (ms), `rps_stdev` (req/s) and
    `errors`; each value is the most allowed, or `null` to report only
    (`0` no longer means "not checked");
  - a flat dict applies to the whole run; a dict keyed by `"*"` and
    transaction names sets each one, and every key works for both (mean,
    max and the standard deviations were whole-run only);
  - a value equal to its limit passes (percentiles failed when equal);
  - percentile limits are checked whether or not the report is printed;
  - unchanged: the whole run reports p50/p90/p98/p99 unless it names
    percentiles, and allows no errors unless it sets `errors`.
- **`--stats-processors`** replaces `--stats-include-processors`:
  `--stats-processors=mite,mite_http` uses only those. Excluding is
  removed (`--stats-exclude-processors`, and the `exclude` argument of
  `mite.stats.Aggregator` and `load_stats_entry_points`): list the
  processors to use instead.
- **`--tuning`** replaces `--spawn-rate`, `--max-loop-delay`,
  `--delay-start-seconds` and `--runner-max-journeys`:
  `--tuning=spawn_rate:200000,max_journeys:500`. Each command accepts only
  the keys it uses. `--min-loop-delay` is removed; it did nothing.
- **`--in-socket` and `--out-socket`** name every component's message
  sockets: where its messages come from and where it sends them. They
  replace `--message-socket`, `--stats-in-socket`, `--stats-out-socket`,
  `--collector-socket`, `--recorder-socket`, the duplicator's `OUT_SOCKET`
  arguments (now repeated `--out-socket`) and the receiver's
  `RECEIVE_SOCKET` argument (now `--in-socket`). Defaults are unchanged.
  `--controller-socket` stays.
- **Processors.** `mite receiver` subscribes to a duplicator and runs one
  processor: by default the collector, so `mite receiver` alone does what
  `mite collector` did, on the same default socket (`tcp://127.0.0.1:14303`).
  `--processor` names another, as a class or factory, optionally called
  with literal arguments (parsed with `ast`, not evaluated):
  `--processor='mite.processors.collector:Collector("logs", roll_after=10000)'`.
  For more than one processor, run more than one receiver. The receiver's
  `--processor` is no longer repeatable.
  - **`mite collector` is removed**, with `--collector-dir`,
    `--collector-roll`, `--collector-filter` and `--collector-use-json`:
    use `mite receiver`, giving the collector's arguments in `--processor`
    to change its settings.
  - **The test commands take `--processor`**, adding to the processors
    they always use (the benchmark's stats and message logging). It
    replaces `--message-processors`.
  - **A `--processor` that's a `RequestStatsOutput` subclass replaces the
    built-in** benchmark stats, created with the same `--benchmark` and
    `--hide-constant-logs` settings; e.g. one overriding `response_time`
    (see "Adjusting response times" in `docs/benchmark.rst`). Only one may
    be given, and it must be named as the class, not a factory.
  - **Test commands no longer collect or record by default.** They wrote
    every message to `collector_data/`, and kept created test data in
    `recorder_data/`; add the processors to do either.
  - **`mite.collector` moves to `mite.processors.collector`**, beside
    `mite.processors`, which loads processors.
- **The recorder becomes the `mite_recorder` plugin.** It keeps the test
  data data creation journeys create, a Sky ID way of managing test data
  rather than something the framework needs, so it moves out of core. It
  still ships with mite, with no extra to install:
  - `mite recorder --in-socket=S --dir=D` (a plugin command) replaces
    `mite recorder --recorder-socket=S --recorder-dir=D`;
  - `--processor=mite_recorder:Recorder` adds it to a test;
  - `from mite_recorder import Recorder` replaces `from mite.recorder
    import Recorder`, and `mite_recorder.message_types` names
    `DATA_CREATED` and `PURGE_DATA`.
  See `docs/plugins/recorder.md`.
- **InfluxDB becomes the `mite_influxdb` plugin**, like the other
  integrations that need an extra (`mite[influxdb]`). It provides the
  `influxdb1://`, `influxdb2://` and `influxdb3://` stats outputs, used as
  before, and the `mite influxdb init` command, which `mite --help` now
  lists under the commands plugins add. Without the extra, both say they
  aren't available on this host, in one line, rather than failing with a
  traceback when the first point is written. `mite.stats_outputs.influxdb`
  moves to `mite_influxdb.output`, `mite.cli.influxdb` to
  `mite_influxdb.cli`, and `mite.exceptions.InfluxConfigError` to
  `mite_influxdb.output`. See `docs/plugins/influxdb.md`.
  - `RequestStatsOutput`, `GenericStatsOutput` (and `FinagleStatsOutput`),
    `MsgOutput` and `DebugMessageOutput` take keyword arguments rather
    than the options dict, e.g.
    `RequestStatsOutput(benchmark=..., hide_constant_logs=...)`.
- **Scenario senders in test mode.** A scenario function that takes a
  `sender` gets the in-process receiver in `scenario test`, so its
  messages reach the stats and processors. The test commands lose
  `--out-socket`, which connected that sender to a socket usually
  nothing listened on.
- **`--journey-logging` is removed.** The stats count errors per journey
  (`mite_journey_error_total`).
- **`--memory-tracing` becomes `MITE_MEMORY_TRACING=SECONDS`**, the
  interval between memory reports (it was fixed at 60 seconds).
- **`mite uncat` becomes `mite cat --repack`**: one command for message
  files, both ways. `mite cat` takes an optional file (standard input
  without one) in either direction. A line that isn't JSON is reported by
  number.
- **`test` and `run` are gone from the test commands.** `mite scenario
  SPEC` and `mite journey SPEC [DATAPOOL]` run a test on this machine. The
  old forms are usage errors; `mite journey test|run SPEC` says what
  changed.
- **`mite journey --runs=N`** stops after N journeys in all, alongside
  `--volume=N`, how many run at once: `--runs=1` replaces
  `mite journey run`, and `--volume=5 --runs=100` runs 100, 5 at a time.
  Without `--runs`, a journey runs until stopped or its datapool runs out,
  as `journey test` did. A journey without a datapool runs with no data.
  `mite.datapools.SingleRunDataPoolWrapper` becomes `LimitedDataPool(runs,
  data_pool=None)`, which also passes check-ins on to the datapool.
- **Options belong to commands.** Each command accepts only its own
  options, plus the global `--log-level`, `--exclude-working-directory` and
  `--message-backend`, which can go before or after the command name. For
  example `mite runner --report` is now an error.
- `mite.logoutput`'s benchmark settings API (`load_benchmark_percentiles`,
  `BenchmarkSpec`, the threshold properties of `RequestStatsOutput`) and
  `mite.cli.test`'s report functions move to `mite.benchmark`.
  `RequestStatsOutput.benchmark_rows` gives the rows to check and report.

##### Added

- `mite COMMAND --help` shows that command's options and examples; `mite
  --help` lists the commands and the global options (39 lines, from 126).
- `mite --version` prints the version (it printed nothing).
- `mite --help` lists only the plugin commands that can run on this host,
  each with the first line of its help text as its summary (it listed
  every registered one, by module). A command whose extra isn't
  installed, such as `influxdb` without `mite[influxdb]`, is left out; one
  that fails to load for another reason is listed with the error.
- `docs/environment.md` lists every environment variable mite reads, and
  explains memory tracing.

##### Fixed

- `mite influxdb init`'s exit status is the process's (it always exited 0).
- A bad `--benchmark` or `--tuning` value, and a test exceeding its
  limits, end with a one-line message rather than a traceback.
- Help texts corrected against the code (which components bind and which
  connect, what the recorder keeps, what `--max-loop-delay` means to the
  controller and the runner).
- `mite receiver` passed processors with only `process_raw_message`
  decoded messages; it now passes them msgpack bytes. It also stops on
  SIGINT or SIGTERM and closes its processors.
- `MsgOutput` popped fields off the messages it logged, so at DEBUG the
  processors after it, including the stats outputs, got messages without
  a `type`.
- `mite cat` stops quietly when its reader closes the pipe (e.g. `| head`).
- `Recorder()` with no directory wrote to `recorded_data`; it defaults to
  `recorder_data`, as `mite recorder` did. It also closes each file after
  appending to it.
- A plugin command made with `mite.cli.command.command`, as mite's own
  are, gets the global options wherever they are on the command line; the
  dispatcher passed it only those after its name.
- The data creation guide awaited `ctx.send(...)`, which isn't a
  coroutine.

##### Migration

| 3.x / earlier 4.0 | 4.0 |
|---|---|
| `--report --max-errors-threshold=25 --benchmark-percentiles=50:0,90:400,98:1100,99:0` | `--benchmark='{"p50": null, "p90": 400, "p98": 1100, "p99": null, "errors": 25}'` |
| `--max-response-time-threshold=2000 --mean-response-time-threshold=300` | `--benchmark='{"max": 2000, "mean": 300}'` |
| `--standard-deviation-response-time-threshold=50 --standard-deviation-req-sec-threshold=5` | `--benchmark='{"stdev": 50, "rps_stdev": 5}'` |
| `--benchmark-percentiles=my.module:spec` with `{"*": {90: 400, "max_errors_threshold": 5}, "Login": {99: 800}}` | `--benchmark=my.module:spec` with `{"*": {"p90": 400, "errors": 5}, "Login": {"p99": 800}}` |
| a `0` percentile threshold (report only) | `null` |
| `--stats-include-processors=mite,mite_http` | `--stats-processors=mite,mite_http` |
| `--stats-exclude-processors=mite_kafka` | `--stats-processors=` listing the ones to use |
| `--spawn-rate=200000 --delay-start-seconds=5` | `--tuning=spawn_rate:200000,delay_start:5` |
| `--runner-max-journeys=500 --max-loop-delay=0.5` | `--tuning=max_journeys:500,max_loop_delay:0.5` |
| `--min-loop-delay=N` | remove it |
| controller, runner, scenario/journey test: `--message-socket=S` | `--out-socket=S` |
| `mite duplicator --message-socket=S1 S2 S3` | `mite duplicator --in-socket=S1 --out-socket=S2 --out-socket=S3` |
| `mite stats --stats-in-socket=S1 --stats-out-socket=S2` | `mite stats --in-socket=S1 --out-socket=S2` |
| `mite exporter --stats-out-socket=S` | `mite exporter --in-socket=S` |
| `mite receiver S --processor=P` | `mite receiver --in-socket=S --processor=P` |
| `mite receiver S --processor=P1 --processor=P2` | one `mite receiver --in-socket=... --processor=...` per processor |
| `mite collector --collector-socket=S` | `mite receiver --in-socket=S` |
| `mite collector --collector-socket=S --collector-dir=D --collector-roll=N --collector-filter=F --collector-use-json` | `mite receiver --in-socket=S --processor='mite.processors.collector:Collector("D", roll_after=N, filter_fn="F", use_json=True)'` |
| `mite recorder --recorder-socket=S --recorder-dir=D` | `mite recorder --in-socket=S --dir=D` |
| `mite scenario test ... --message-processors=mite.logoutput:RequestStatsOutput,mite.logoutput:MsgOutput,X` | `mite scenario test ... --processor=X` |
| test commands' `--collector-dir=D` (always on) | `--processor='mite.processors.collector:Collector("D")'` (only when wanted) |
| test commands' `--recorder-dir=D` (always on) | `--processor='mite_recorder:Recorder("D")'` (only when wanted) |
| test commands' `--out-socket` / `--message-socket` | remove it |
| `--journey-logging` | remove it; see `mite_journey_error_total` |
| `--memory-tracing` | `MITE_MEMORY_TRACING=60` |
| `mite scenario test SPEC ...` | `mite scenario SPEC ...` |
| `mite journey test SPEC [DATAPOOL] ...` | `mite journey SPEC [DATAPOOL] ...` |
| `mite journey run SPEC [DATAPOOL] ...` | `mite journey SPEC [DATAPOOL] --runs=1 ...` |
| `SingleRunDataPoolWrapper(pool)` | `LimitedDataPool(1, pool)` |
| `mite scenario test APP.sky_stubbed_nft:short_benchmark_scenario --report --hide-constant-logs --max-errors-threshold=25 --benchmark-percentiles=50:0,90:400,98:1100,99:0` | `mite scenario APP.sky_stubbed_nft:short_benchmark_scenario --hide-constant-logs --benchmark='{"p50": null, "p90": 400, "p98": 1100, "p99": null, "errors": 25}'` |
| `mite uncat < messages.json` | `mite cat --repack < messages.json` (or `mite cat --repack messages.json`) |
| `RequestStatsOutput(opts)` | `RequestStatsOutput(benchmark=..., hide_constant_logs=...)` |
| `--message-processors=my.module:AdjustedStatsOutput,mite.logoutput:MsgOutput` | `--processor=my.module:AdjustedStatsOutput` |
| `from mite.collector import Collector` | `from mite.processors.collector import Collector` |
| `from mite.recorder import Recorder` | `from mite_recorder import Recorder` |
| `from mite.stats_outputs.influxdb import ...` | `from mite_influxdb.output import ...` |
| `from mite.exceptions import InfluxConfigError` | `from mite_influxdb.output import InfluxConfigError` |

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
