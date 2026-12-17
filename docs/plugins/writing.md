# Writing a plugin

A mite plugin is an ordinary Python package that gives journeys a way to talk
to some protocol or tool, and can add stats, stats outputs and `mite`
commands. You don't need to change mite to add one: core mite never imports
or names a plugin. Plugins depend on core, and register with it through
[entry points](https://packaging.python.org/en/latest/specifications/entry-points/)
in their `pyproject.toml`.

This page walks through each extension point, using a hypothetical
`mite_grpc` plugin. The plugins that ship with mite (`mite_http`,
`mite_selenium`, `mite_browser` and so on) follow the same rules, and are
good examples to read.

| Entry point group | What a plugin registers | Details |
|---|---|---|
| `mite_stats` | Stat definitions, aggregated by default | {doc}`../stats` |
| `mite_stats_opt_in` | Stat definitions, aggregated only when named | {doc}`../stats` |
| `mite_benchmark_requests` | Message types the benchmark counts as requests | {doc}`../stats` |
| `mite_stats_outputs` | Places to send aggregated stats, by URL scheme | {doc}`../components` |
| `mite_commands` | New `mite` commands | below |

All of them together:

```toml
[project.entry-points.mite_stats]
mite_grpc = "mite_grpc.stats:STATS"

[project.entry-points.mite_stats_opt_in]
mite_grpc_extended = "mite_grpc.stats:EXTENDED_STATS"

[project.entry-points.mite_benchmark_requests]
mite_grpc = "mite_grpc.message_types:BENCHMARK_REQUESTS"

[project.entry-points.mite_stats_outputs]
statsd = "mite_grpc.statsd:statsd_output"

[project.entry-points.mite_commands]
grpc-describe = "mite_grpc.cli:main"
```

If a plugin's dependencies aren't installed, mite skips its stats and
benchmark request types with a warning, and reports a one-line error if
someone asks for its stats output or command, so a plugin never breaks a mite
install that doesn't use it.

## The journey decorator

Most plugins give journeys an API object on the context, through a decorator
that sets it up before the journey runs and cleans it up after:

```python
from contextlib import asynccontextmanager
from functools import wraps


@asynccontextmanager
async def _grpc_context(ctx):
    ctx.grpc = GrpcClient(ctx)
    try:
        yield
    finally:
        await ctx.grpc.close()
        del ctx.grpc


def mite_grpc(func):
    @wraps(func)  # keeps the journey's name, which tracing uses
    async def wrapper(ctx, *args, **kwargs):
        async with _grpc_context(ctx):
            return await func(ctx, *args, **kwargs)

    return wrapper
```

## Message types

Plugins report what happened by sending messages on mite's message bus with
`ctx.send(message_type, **fields)`; mite adds the time, the current
transaction and the fields identifying the test and journey. Name your
message types once, in your own `message_types` module, and use the
constants both where you send them and in your stats, so they can't drift
apart:

```python
# mite_grpc/message_types.py
GRPC_METRICS = "grpc_metrics"

# Counted as requests by the benchmark (see below)
BENCHMARK_REQUESTS = (GRPC_METRICS,)
```

```python
ctx.send(GRPC_METRICS, method=method, status=status, total_time=elapsed)
```

### Naming

Follow the names the bundled plugins use, so stats and dashboards read the
same across plugins:

| What | Convention | Examples |
|---|---|---|
| Message type | `<plugin>_<what>_metrics`, lower case | `http_metrics`, `selenium_page_load_metrics`, `playwright_paint_metrics` |
| Time fields | seconds, as floats, ending `_time` | `total_time`, `dns_lookup_time`, `time_to_first_byte` |
| Size fields | bytes, as integers | `download_size`, `upload_size` |
| Stat | `mite_<plugin>_<what>_<unit>`; counters end `_total` | `mite_http_response_total`, `mite_http_response_time_seconds`, `mite_http_download_size_bytes` |

`<plugin>` is the protocol or tool without the `mite_` prefix, which keeps
message types unique across plugins. The fields the benchmark reads are
fixed; see [Benchmark requests](#benchmark-requests).

Report failures by raising an exception (ideally a `mite.exceptions.MiteError`)
inside the journey's transaction, rather than with a message type of your
own: mite turns it into an `error` or `exception` message, which the stats
and the benchmark already count.

## Stats

A stats entry point is a collection of stat definitions: `Counter`,
`Accumulator`, `Gauge` or `Histogram` from `mite.stats`, each with a name, a
matcher choosing the messages it counts and an extractor taking labels (and
a value) from them:

```python
# mite_grpc/stats.py
from mite.stats import Counter, Histogram, extractor, matcher_by_type

from .message_types import GRPC_METRICS

STATS = (
    Counter(
        name="mite_grpc_response_total",
        matcher=matcher_by_type(GRPC_METRICS),
        extractor=extractor("test journey transaction method status".split()),
    ),
    Histogram(
        name="mite_grpc_response_time_seconds",
        matcher=matcher_by_type(GRPC_METRICS),
        extractor=extractor(["transaction"], "total_time"),
        bins=[0.001, 0.01, 0.05, 0.1, 0.5, 1, 5],
    ),
)
```

Register stats that most tests don't need under `mite_stats_opt_in` instead
of `mite_stats`; they're only aggregated when named in
`--stats-processors`. You can also add a new kind of stat. See
{doc}`../stats` for matchers, extractors and custom stat types.

## Benchmark requests

The exact statistics behind `mite scenario test` and `mite journey test`
(the console output and `--benchmark`'s report and limits) count
requests by message type. Register yours under `mite_benchmark_requests`, as
a collection of message type names. Each message of those types is one
request, and the benchmark reads these fields from it:

| Field | Required | Meaning |
|---|---|---|
| `total_time` | yes | The request's response time, in seconds. A message without one isn't counted (logged once at DEBUG), so leave it out when your timings aren't available rather than sending 0 |
| `download_size` | no | Bytes received, added to the report's "data transferred" |
| `transaction` | added by mite | Puts the request in its transaction's row, if that transaction is configured; send it from inside the journey's transaction |

All registered request types share one set of statistics, so document what
your `total_time` measures (a single call, a whole page load, ...): users
mixing plugins in one journey need that to read the report. See
{doc}`../benchmark` for how the benchmark combines them.

## Stats outputs

A stats output sends aggregated stats somewhere, such as a metrics database.
Users choose outputs with `--stats-output=URL`, and the URL scheme is the
entry point name. The entry point is a factory, called with the parsed URL
(`mite.stats_outputs.OutputURL`) and the command line options, that returns
an object with `send(dump)` and `close()`:

```python
# mite_grpc/statsd.py
from mite.stats_outputs import OutputURL


def statsd_output(url: OutputURL, opts):
    """statsd://HOST[:PORT][?prefix=NAME]"""
    url.check(params=("prefix",))  # rejects a path or unknown parameters
    port = 8125 if url.port is None else url.port  # not `or`: port 0 is valid
    return StatsdSender(url.host, port, url.params.get("prefix", "mite"))
```

`url.check`, `url.flag` and `url.error` raise errors that `mite` reports as
one line. Read credentials from environment variables named by URL
parameters, never from the URL itself. See {doc}`../components` and
{doc}`influxdb` for the dump format and a full example.

## Commands

A plugin adds a `mite` command by registering a function under
`mite_commands`. When the command name isn't one of mite's own, `mite`
applies its global options and calls the function with the command line
**from the command name onwards**. The function's return value is the exit
status (`None` means 0).

```python
# mite_grpc/cli.py
"""\
Describe a gRPC service.

Usage:
    mite grpc-describe SERVICE_ADDRESS [--timeout=SECONDS]

Options:
    --timeout=SECONDS  How long to wait for the service [default: 5]
"""

import docopt


def main(argv):
    opts = docopt.docopt(__doc__, argv=argv)
    describe(opts["SERVICE_ADDRESS"], float(opts["--timeout"]))
```

- Because the command line starts with the command name, a usage line
  written as `mite grpc-describe ...` parses as-is. Any argument parser works;
  docopt is what mite itself uses.
- Global options go **before** the command name and are handled by mite, e.g.
  `mite --log-level=DEBUG grpc-describe localhost:50051`. Everything after it,
  including `--help`, is yours.
- Or build the command with `mite.cli.command.command`, as mite's own
  commands and `mite_recorder`'s `mite recorder` are. It parses your usage
  text together with the global options, sets up logging and the Python path,
  and reports mite's option errors in one line; the global options then work
  before or after the command name, and your function gets the parsed options:

  ```python
  from mite.cli.command import command

  @command(__doc__)
  def main(opts):
      describe(opts["SERVICE_ADDRESS"], float(opts["--timeout"]))
  ```

  Your command's `--help` lists the global options after yours, so leave them
  out of your usage text.
- Give your usage text examples, as `mite`'s own commands do. With docopt,
  don't let a line in it start with an option (e.g. a wrapped example):
  docopt reads such a line as another definition of that option.
- `mite --help` lists the commands plugins add, if they can run: a command
  whose dependencies aren't installed (its extra wasn't) is left out. Its
  summary there is the first line of your usage text (or of your module's
  docstring), so start that text with a one-line summary and a blank line, as
  mite's own commands do.
- mite's own commands always win: a plugin command with the same name as one
  of them is never run.
- If your plugin can't be imported (e.g. a dependency isn't installed),
  `mite` prints a one-line error naming the command instead of a traceback.

Plugins add new commands; they can't add options to mite's own commands.

Test a command by calling it with an argument list:

```python
def test_describe():
    assert main(["grpc-describe", "localhost:50051", "--timeout=1"]) is None
```

## Tracing

To let users trace your plugin's journeys with OpenTelemetry, offer a traced
version of your decorator built on `mite.otel.traced_journey`, which puts the
journey in a span and gives its transactions spans. Code you've patched can
check `mite.otel.instrumentation.is_in_traced_journey()` to add spans of its
own. See {doc}`../otel`, and `mite_http.otel.mite_http_traced` for a full
example.

## Keeping core free of plugins

Plugins depend on core mite; core mite never depends on a plugin. Inside the
mite repository, `test/test_core_isolation.py` fails if any module in
`mite/` imports a plugin package (`mite_*`), even inside a function. If a
plugin needs something from core that isn't there, add a generic extension
point to core rather than plugin-specific code.

## Processors or commands?

To handle the messages of a test (keep some of them, forward them, alert on
them), ship a **processor**: a class with `process_message` and/or
`process_raw_message` (see {doc}`../components`). It then works everywhere
without more code: in a test on one machine with
`mite scenario test ... --processor=mite_myplugin:MyProcessor`, and in a
distributed test in its own `mite receiver --processor=mite_myplugin:MyProcessor`.

Also ship a **command** only when your processor is a role operators deploy the
same way every time, so it deserves a name and options of its own. That's
what `mite_recorder` does: `mite recorder --in-socket=S --dir=D` runs its
`Recorder` processor in a receiver, in a few lines built with
`mite.cli.command.command`.
