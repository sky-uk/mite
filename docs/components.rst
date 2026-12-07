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
passed from the collector.  As many stats daemons can be run as is
necessary to achieve desired throughput. It can be passed an optional
in and out socket, but in our case we'll just run it with default
sockets.

.. code-block:: sh

    mite stats

The default in socket is ``tcp://127.0.0.1:14304``` which we previously
told our duplicator to output on.  The default output socket is on
port 14305.

Collector
---------

The mite collector is an optional component designed to write the raw
logs to files.  It defaults to writing 10000 log lines to a file before
rolling and timestamping the file.  The most recent file is named
``current``.  Again, as many of these can be run as is necessary to
achieve throughput.  However, each collector must be passed a different
``--collector-dir``, to avoid them overwriting each otherʼs logs.  The
log lines will be round-robined across all the collectorsʼ output
directories.

.. code-block:: sh

   mite collector --collector-dir mite-logs

.. _recorder-component:

Recorder
--------

The mite recorder is an optional component designed to record data to
disk.  It can be used for storing values created during
:ref:`data creation scenarios <data-creation-scenarios>`, handling
messages of the type ``data_created`` to write data and ``purge_data``
to delete old recorded values.  There is an optional ``--recorder-dir``
argument to specify a folder where files are created.

.. code-block:: sh

   mite recorder

Logs are compressed with `msgpack`_; the repo includes a ``cat_msgpack.py``
script for quickly dumping their contents (but the most common usage will
be to read them in programmatically in test journey files).  We could also
have specified an optional inbound socket but here we are relying on the
default of ``tcp://127.0.0.1:14303``, previously specified as an output
socket for the duplicator.

.. _msgpack: https://msgpack.org/index.html

.. _receiver-component:

Receiver
--------

The mite receiver component is a generic mechanism that can perform tasks
not limited to fulfilling a single role (eg. stats, collector). This allows
changing a mite pipeline more easily, without introducing new processes and
network components. A ``mite.cli.receiver`` instance can have multiple custom
``processors`` connected to it as either listeners or raw listeners and can
dispatch incoming messages to them.

.. code-block:: sh

   mite receiver tcp://127.0.0.1:14303 \
    --processor=my.custom.processors:StatsProcessor \
    --processor=my.custom.processors:CollectorProcessor

   mite receiver tcp://127.0.0.1:14310 \
    --processor=my.custom.processors:PrintProcessor

**Example custom processors:**

.. code-block:: python

    import os
    from uuid import uuid4

    from mite import collector
    from mite.stats import Aggregator
    from mite.zmq import Sender


    class StatsProcessor:
        def __init__(self):
            sender = Sender()
            sender.bind("tcp://127.0.0.1:14310")
            self.stats = Aggregator([sender])

        def process_message(self, message):
            return self.stats.process(message)

    class CollectorProcessor:
        def __init__(self):
            self.collector = collector.Collector(collector_id=str(uuid4()))

        def process_raw_message(self, message):
            return self.collector.process_raw_message(message)

    class PrintProcessor:
        def process_message(self, message):
            print(message)

Plugin commands
---------------

Plugins can add their own ``mite`` commands through the ``mite_commands``
entry point group, without changing mite. Each entry point names a function
called with the command line from the command name onwards, the same as
mite's own commands; the global options before the command name apply as
usual. ``mite --help`` lists the commands installed plugins add. For example, ``mite_browser`` adds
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
  InfluxDB; give one URL per server. See :doc:`influxdb`.

.. code-block:: sh

   mite exporter --stats-output=prometheus://0.0.0.0:9301
   mite exporter --stats-output=prometheus://0.0.0.0:9301 \
       --stats-output=influxdb3://influx-a:8181/mite \
       --stats-output=influxdb2://influx-b:8086/my_org/mite?token_env=INFLUX_B_TOKEN

Credentials never go in the URL; outputs read them from environment
variables, named by parameters such as ``token_env``.

The same ``--stats-output`` option on ``mite scenario test`` and
``mite journey test`` sends stats straight from the test process, without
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
