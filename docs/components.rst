===============
Mite components
===============

Distributed components
======================

In order to achieve high throughput, it's necessary to split mite into
discrete components and distribute them across cores/machines.  Mite as
an entity consists of a number of these components, each with their own
responsibilities for test control, execution and/or data collection.

Message transport
------------------

Every component below communicates over a message bus, selected with the
global ``--message-backend`` flag (default ``ZMQ``).  ``nanomsg`` is also
available via the ``nanomsg`` extra (``pip install mite[nanomsg]``). It
needs the ``libnanomsg`` C library and has no prebuilt PyPI wheel, so it
compiles from source on install.  Use ``ZMQ`` unless you specifically need
``nanomsg``.

Duplicator
----------

The mite duplicator is responsible for ingesting messages from multiple
sources and then duplicating them to other components.  It ensures that
messages that arrive at an incoming socket are distributed exactly once
to each of N outgoing sockets.  It is usually the first component to
start.  The controller and runners feed their logs into the duplicator
and cannot run without it.  Only one duplicator can run at a time.

To start the duplicator with one in socket and two out sockets, for the
stats and collector components, run the following.

.. code-block:: sh

   mite duplicator --in-socket=tcp://0.0.0.0:14302 --out-socket=tcp://0.0.0.0:14303 --out-socket=tcp://0.0.0.0:14304

Every component that passes messages on names its sockets the same way:
``--in-socket`` for where its messages come from and ``--out-socket`` for
where it sends them.  The duplicator and the exporter bind their sockets;
every other component connects to one of theirs.  The controller and its
runners also share ``--controller-socket``.  Each command's ``--help``
gives its defaults.

Stats
-----

The mite stats component aggregates statistics out of the messages
passed on by the duplicator.  As many stats daemons can be run as is
necessary to achieve desired throughput. It can be passed an optional
in and out socket, but in our case we'll just run it with default
sockets.

.. code-block:: sh

    mite stats

The default in socket is ``tcp://127.0.0.1:14304``, which we previously
told our duplicator to output on.  The default output socket is on
port 14305.

.. _receiver-component:

Receiver and processors
-----------------------

**Processors are how you extend what mite does with the messages of a
test**: keep them, forward them somewhere, alert on them.  You write a
processor once and it runs in a test on one machine (the test commands'
``--processor``) and in a distributed test (``mite receiver``).  To ship one
in a plugin, see :doc:`plugins/writing`.

.. note::

   These processors handle messages.  They aren't the *stats processors*
   that ``mite stats`` and ``--stats-processors`` choose, which are sets
   of stat definitions that plugins register (see :doc:`stats`).

``mite receiver`` reads the messages from one of the duplicatorʼs out
sockets and passes them to a **processor**: by default the collector,
which keeps them in files.  ``--processor`` names another, as a class or
factory (``module:attribute``), optionally called with literal arguments,
which are parsed rather than evaluated:

.. code-block:: sh

   # the collector, with its defaults: like mite collector before 4.0
   mite receiver --in-socket=tcp://127.0.0.1:14303

   mite receiver --in-socket=tcp://127.0.0.1:14303 \
       --processor='mite.processors.collector:Collector("mite-logs", roll_after=10000)'

   mite receiver --in-socket=tcp://127.0.0.1:14307 --processor=my_tests.processors:PrintProcessor

**Each receiver runs one processor.**  For more than one, run more than one
receiver, each on its own duplicator out socket (or sharing one, if they
should share the messages; see below).

A processor has a ``process_message(message)`` method, given each message
as a dict, and/or a ``process_raw_message(raw)`` method, given it as
msgpack bytes.  If it has a ``close()`` method, thatʼs called when the
receiver stops (on SIGINT or SIGTERM).  The test commands take the same
``--processor`` option, adding to the processors they always use; there
it's repeatable, as a test runs in one process.

.. code-block:: python

   # my_tests/processors.py
   class PrintProcessor:
       def process_message(self, message):
           print(message)

mite has one processor of its own, the collector.  Plugins can provide
others, which are used the same way: ``mite_recorder`` keeps the test data
that data creation journeys create (see :doc:`plugins/recorder`).

.. _collector-component:

Collector
~~~~~~~~~

``mite.processors.collector:Collector`` writes every message to files, for reading
with ``mite cat``:

.. code-block:: python

   Collector(target_dir="collector_data", roll_after=100000, collector_id=None,
             filter_fn=None, use_json=False)

It writes to ``current`` in ``target_dir``, which is moved aside every
``roll_after`` messages to a file named after its start and end times (and
``collector_id``, if given).  ``filter_fn`` is a function, or its
``module:attribute`` spec, given each message as msgpack bytes; only those
it returns true for are written.  ``use_json`` writes JSON lines rather
than msgpack.

To keep up with more messages, run several receivers with collectors on
the same duplicator out socket: the messages are shared between them.
Give each its own ``target_dir``, or they overwrite each otherʼs files.

Configuring processors in code
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``--processor`` arguments can only be literals.  For anything more, such
as a filter function or a setting computed at start-up, write a function
that returns the processor and name it, without arguments:

.. code-block:: python

   # my_tests/receivers.py
   import os

   import msgpack

   from mite.processors.collector import Collector


   def _is_error(raw):
       # The collector's filter is given each message as msgpack bytes
       return msgpack.unpackb(raw, raw=False).get("type") in ("error", "exception")


   def error_logs():
       return Collector("error-logs", filter_fn=_is_error, use_json=True)


   def all_logs():
       # A directory from the environment, e.g. set by the deployment
       return Collector(os.environ.get("LOG_DIR", "collector_data"))

.. code-block:: sh

   mite receiver --in-socket=tcp://duplicator:14303 --processor=my_tests.receivers:error_logs
   mite receiver --in-socket=tcp://duplicator:14307 --processor=my_tests.receivers:all_logs

The same works with the test commands' ``--processor``.  It also avoids
quoting: a bare ``module:attribute`` needs none, which helps where the
command line passes through another layer, such as a shell ``eval`` in a
container entrypoint.

A factory can also return your own processor class with any setup it
needs; it only has to have ``process_message`` and/or
``process_raw_message``.

Plugin commands
---------------

Plugins can add their own ``mite`` commands through the ``mite_commands``
entry point group, without changing mite. Each entry point names a function
called with the command line from the command name onwards, the same as
mite's own commands; the global options before the command name apply as
usual. ``mite --help`` lists the commands plugins add that can run on this host. For example, ``mite_browser`` adds
``mite har``:

.. code-block:: toml

   [project.entry-points.mite_commands]
   har = "mite_browser.har_to_mite:main"

See :doc:`plugins/writing` for how to write one.

Exporter
--------

The exporter binds to the socket the stats components publish their dumps
on, combines the dumps from every stats component, and sends them to one or
more stats outputs. Each output is a URL given with ``--stats-output=URL``;
repeat it for several outputs:

* ``prometheus://HOST:PORT`` serves an http ``/metrics`` endpoint for the
  :ref:`prometheus <prometheus-doc>` time series database to scrape
  (default ``127.0.0.1:9301``).
* ``influxdb1://``, ``influxdb2://`` and ``influxdb3://`` push the stats to
  InfluxDB; give one URL per server.  They come from the ``mite_influxdb``
  plugin, which needs ``mite[influxdb]``; see :doc:`plugins/influxdb`.

.. code-block:: sh

   mite exporter --stats-output=prometheus://0.0.0.0:9301
   mite exporter --stats-output=prometheus://0.0.0.0:9301 \
       --stats-output=influxdb3://influx-a:8181/mite \
       --stats-output=influxdb2://influx-b:8086/my_org/mite?token_env=INFLUX_B_TOKEN

Credentials never go in the URL; outputs read them from environment
variables, named by parameters such as ``token_env``.

The same ``--stats-output`` option on ``mite scenario`` and
``mite journey`` sends stats straight from the test process, without
separate stats and exporter components.

Further outputs can be added by plugins through the ``mite_stats_outputs``
entry point group, named after the URL scheme they handle. Each entry point
is a factory, called with the parsed URL (``mite.stats_outputs.OutputURL``)
and the command line options, that returns an object with ``send(dump)`` and
``close()`` methods. See :doc:`plugins/writing`.

.. _prometheus: https://prometheus.io/

Runners
-------

The mite runners are the component responsible for injecting the load
into the system under test.  As many of these can be created as is
necessary for the volume of load you are injecting, but for optimum
performance you should make sure that each has a whole CPU core on
which to run.  The runner needs two arguments, a socket it can use to
talk to the controller and a message socket it can use to send messages
to the duplicator.  In the below instance we'll let it use the defaults
of 14301 for communicating with the controller and 14302 for  messages
out to the duplicator.

.. code-block:: sh

    mite runner

Controller
----------

The last component to run is the mite controller.  It dictates the
scenario to run, loads and distrbutes the config to the runners and is
responsible for managing the work that the runners are doing.  As all
our components are set up to use default sockets, we just have to
specify the scenario to run, in the format of a python importable module
and a name in that module (separated by a colon).

.. code-block:: sh

    mite controller mite.example:scenario
