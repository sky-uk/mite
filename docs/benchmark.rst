=================
Benchmark testing
=================

A benchmark run is a short ``mite scenario test`` (or ``mite journey
test``) that prints a report at the end and exits with status 1 if any
limit is exceeded.  This makes it suitable as a pass/fail gate in a CI
pipeline.

Running a benchmark
-------------------

Give ``--benchmark`` the limits to check:

.. code-block:: sh

   mite scenario test my_tests.scenarios:benchmark_scenario \
       --hide-constant-logs \
       --benchmark='{"p50": null, "p90": 400, "p98": 1100, "p99": null, "errors": 25}'

``--benchmark`` prints the report when the run finishes.
``--hide-constant-logs`` hides the stats that are otherwise logged every
two seconds, leaving just the report.

When the run finishes, mite checks each limit, logs an error for every one
exceeded and exits with status 1 if there were any.  Without
``--benchmark`` there's no report, but the run still fails on any error
(see `Defaults`_).

Settings
--------

``--benchmark`` takes one dictionary of settings, written as any of:

- **inline JSON**, starting with ``{``, as above;
- **a path to a .json file**: ``--benchmark=benchmarks/login.json``;
- **a spec** naming a dictionary in Python (``python.module:name``, as for
  scenarios and ``--config``): ``--benchmark=my_tests.benchmarks:login``.

Each key is something to report, and its value the most allowed, or
``null`` (``None`` in Python) to report it without checking it.  A value
equal to its limit passes.

==============  ====================================================  ==============
Key             What                                                  Limit in
==============  ====================================================  ==============
``p1``-``p99``  That percentile of the response times                 milliseconds
``mean``        The mean response time                                milliseconds
``max``         The slowest response                                  milliseconds
``stdev``       The standard deviation of response times              milliseconds
``rps_stdev``   The standard deviation of requests per second         requests/s
``errors``      The number of errors and exceptions                   a count
==============  ====================================================  ==============

Any other key is rejected, as is a negative or non-numeric limit.

Response times are taken from the ``total_time`` of each request, not
from the duration of the transactions or journeys around them.  See
`What counts as a request`_ for what that is for each plugin, and how
requests of different kinds are combined.

Percentiles are interpolated linearly between the two nearest response
times, so they never exceed the slowest response.

Per transaction
~~~~~~~~~~~~~~~

A flat dictionary, as above, applies to the run as a whole.  To report and
check transactions too, key the settings by transaction name, with ``"*"``
for the run as a whole:

.. code-block:: python

   # my_tests/benchmarks.py
   login = {
       "*": {"p50": None, "p90": 400, "p99": None, "errors": 5},
       "Log in": {"p90": 300, "p99": 800, "mean": 150, "errors": 0},
       "Log in :: Fetch token": {"p99": 500},
   }

- ``"*"`` is a literal key, not a wildcard pattern.
- Every other key is a transaction name, as passed to
  ``ctx.transaction(...)``, and must match exactly.  Nested transactions
  use their full name, joined with ``" :: "``; a request or error is only
  counted against its innermost transaction, not its parents.
- A transaction's settings stand alone; they aren't merged with ``"*"``.
- Only the transactions listed are reported and checked.  Requests and
  errors in any other transaction, or outside a transaction, still count
  towards the run as a whole.
- Transactions with the same name in different journeys are combined.

Defaults
~~~~~~~~

- The run as a whole reports ``p50``, ``p90``, ``p98`` and ``p99`` unless
  its settings name percentiles.
- The run as a whole allows **no errors** unless its settings set
  ``errors``, with or without ``--benchmark``.  Use ``"errors": null`` to
  report errors without failing on them.
- A transaction only reports and checks what it lists; its errors are only
  checked if it sets ``errors``.

What counts as a request
------------------------

Plugins register which of their messages are requests (see
:doc:`plugins/writing`).  Each such message is one request, and its
``total_time`` is one response time.  What that time measures depends on
the plugin:

.. list-table::
   :header-rows: 1
   :widths: 15 25 45 15

   * - Plugin
     - Request
     - ``total_time``
     - In data transferred
   * - ``mite_http``
     - ``http_metrics``: each HTTP request
     - The whole request, from name lookup and connecting to the last byte
       received (curl's total time)
     - Yes (``download_size``)
   * - ``mite_selenium``
     - ``selenium_page_load_metrics``: each page load
     - The whole page load, to the end of the load event (the browser's
       navigation timing ``duration``)
     - No
   * - ``mite_playwright``
     - ``playwright_page_load_metrics``: each navigation response
     - The page's main document only, from sending the request to its last
       byte; not the whole page load
     - No

``mite_selenium`` and ``mite_playwright`` also register
``*_network_resource_metrics``, which they don't send themselves but a
journey can.  A request message without a ``total_time``, which a browser
plugin sends when the browser has no timings for a page, isn't counted.

How requests are combined:

- **The** ``*`` **row** pools every request of every registered type into one
  set of response times.  A journey that makes API calls with ``mite_http``
  and loads pages with ``mite_selenium`` gets one mean, standard deviation
  and set of percentiles across both, so fast API calls and slow page loads
  pull each other's figures.  Requests per second count both, too.
- **Transaction rows** only include the requests made in that transaction
  (the innermost one, combined across journeys).  To report and check
  different kinds of request separately, make them in different
  transactions and configure each one, as in `Per transaction`_.
- **Errors** are counted from any transaction, whichever plugin raised them;
  they don't depend on what's registered as a request.

Adjusting response times
------------------------

Some tests add time to their responses on purpose: a stub that delays its
replies to behave like a slow dependency, for example.  The benchmark then
reports, and checks, that time too.  To leave it out, or to count response
times differently in any other way, subclass
``mite.logoutput:RequestStatsOutput`` and override ``response_time``:

.. code-block:: python

   # my_tests/benchmark.py
   from mite.logoutput import RequestStatsOutput


   class LessInjectedDelay(RequestStatsOutput):
       """Leave out the delay our stubs add, which journeys put in each
       request message's injected_delay field (in seconds)."""

       def response_time(self, message):
           total_time = super().response_time(message)
           if total_time is None:
               return None
           return max(total_time - message.get("injected_delay", 0), 0)

Then give it to the test with ``--processor``, where it replaces the
built-in ``RequestStatsOutput``:

.. code-block:: sh

   mite scenario test my_tests.scenarios:benchmark_scenario --benchmark='{"p90": 400}' \
       --processor=my_tests.benchmark:LessInjectedDelay

- ``response_time(message)`` is called for each request message (see
  `What counts as a request`_) and returns the seconds to count, or ``None``
  not to count the request at all.  The default returns its ``total_time``.
- Don't change ``message``: every processor is given the same one.  Return
  the adjusted time instead.
- The report, the limits and the console output all use it, for the
  ``*`` row and each transaction.  It still counts every protocol's
  requests, as the built-in does.
- mite creates it as it would the built-in, with ``--benchmark`` and
  ``--hide-constant-logs``, so name the class itself, not a function that
  returns one.  Arguments you give it (``--processor='...:LessInjectedDelay(period=5)'``)
  are added to those.
- Only one ``--processor`` can be a ``RequestStatsOutput`` subclass; the test
  exits before starting if there's more than one.
- The stats outputs (``--stats-output``, Prometheus and InfluxDB) aren't
  affected; to adjust those, a plugin registers stats of its own (see
  :doc:`stats`).

The report
----------

The report has two tables, **Latency** and **Req/Sec**, followed by a
summary of total requests, duration and data transferred.  Each table
has one row for the run as a whole, labelled ``*``, followed by one row
per transaction in the settings, in alphabetical order.

.. code-block:: text

   Latency
   +---------------+----------+-----+----------+-------------+-------------+--------+
   | Transaction   |   Avg    | ... | 50 %tile |  90 %tile   |  99 %tile   | Errors |
   +---------------+----------+-----+----------+-------------+-------------+--------+
   | *             | 169.57ms | ... | 120.00ms | 440.00ms ✗  |  678.00ms   |  2 ✗   |
   |               |          |     |          | ≤400.00ms   |             |   ≤0   |
   +---------------+----------+-----+----------+-------------+-------------+--------+
   | Fetch profile | 600.00ms | ... |    -     |      -      | 698.00ms ✗  |  1 ✓   |
   |               |          |     |          |             | ≤650.00ms   |   ≤3   |
   +---------------+----------+-----+----------+-------------+-------------+--------+
   ✓ pass  ✗ fail  Limits are the most allowed

**Latency** shows the mean, minimum, maximum, standard deviation, the
percentage of responses within one standard deviation of the mean, a
column for every percentile any row reports, and the error count.

- Where a result has a limit, the cell is coloured, marked ``✓`` (pass)
  or ``✗`` (fail), and shows the limit underneath.
- A result without a limit shows just the value.
- ``-`` marks a percentile that row doesn't report.

**Req/Sec** shows the same statistics for requests per second, sampled
every two seconds, with each row's request and error counts.  Its
``Std Dev`` cell shows the ``rps_stdev`` limit.

``N/A`` is shown where there isn't enough data: percentiles and standard
deviations need at least two samples.  A limit that can't be checked for
this reason is logged as a warning rather than failing the run, as is a
transaction that recorded no responses (usually a sign its name doesn't
match).
