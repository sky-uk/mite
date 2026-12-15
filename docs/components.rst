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
available: selecting it emits a warning that nanomsg
support will move to an optional extra ahead of a future mite 4.0 release,
with no functional change today.  Use ``ZMQ`` unless you specifically need
``nanomsg``.

Duplicator
----------

The mite duplicator is responsible for ingesting messages from multiple
sources and then duplicating them to other components.  It ensures that
messages that arrive at an incoming socket are distributed exactly once
to each of N outgoing sockets.  It is usually the first component to
start.  The controller and runners feed their logs into the duplicator
and cannot run without it.  Only one duplicator can run at a time.

To start the duplicator with one inbound socket (``--message-socket``)
and two outbound sockets (the remaining arguments) for the stats and
collector components, run the following.

.. code-block:: sh

   mite duplicator --message-socket=tcp://0.0.0.0:14302 tcp://127.0.0.1:14303 tcp://127.0.0.1:14304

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

.. _collector-component:

Collector
---------

The mite collector is an optional component designed to write the raw
logs to files.  It defaults to writing 100000 log lines to a file before
rolling and timestamping the file.  Set ``--collector-roll`` to change
that number.  Again, as many of these can be run as is necessary to
achieve throughput.  However, each collector must be passed a different
``--collector-dir``, to avoid them overwriting each otherʼs logs.  The
log lines will be round-robined across all the collectorsʼ output
directories.

.. code-block:: sh

   mite collector --collector-dir mite-logs

The collector writes the file ``current`` and the file
``current_start_time``, which holds the Unix time at which ``current``
began.  When ``current`` reaches the roll size, the collector renames it
to ``<start>_<end>_<counter>``.  Here ``start`` and ``end`` are Unix
times in whole seconds and ``counter`` counts up from 0.  If the
collector has an id, the id sits before the counter.  Nothing deletes
old files, so clear the directory yourself when you no longer need them.

Reading the files
~~~~~~~~~~~~~~~~~

The collector writes `msgpack`_ by default, which you cannot read
directly.  ``mite cat`` prints a file as one JSON object per line.  It
also reads the msgpack files that the recorder writes.  The option
``--prettify-timestamps`` converts the ``time``, ``start_time`` and
``end_time`` fields to ISO dates.

.. code-block:: sh

   mite cat collector_data/current
   mite cat --prettify-timestamps collector_data/current

You can pipe the output to tools such as ``grep`` or ``jq``.  Mite does
not depend on either of them.  If you start the collector with
``--collector-use-json``, it already writes JSON lines, so you do not
need ``mite cat`` for those files.

.. warning::

   Every local run creates a ``collector_data/`` directory and a
   ``recorder_data/`` directory in the current working directory.  This
   covers ``mite scenario test``, ``mite journey test`` and
   ``mite journey run``, and it covers a collector or recorder you start
   with the default options.  If you run mite inside a git repository,
   you can commit these folders by mistake.  Add ``collector_data/`` and
   ``recorder_data/`` to your ``.gitignore``.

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

Logs are compressed with `msgpack`_.  The most common usage is to read
them programmatically in test journey files.  We could also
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
    from mite.cli import stats
    from mite.zmq import Sender


    class StatsProcessor:
        def __init__(self):
            sender = Sender()
            sender.bind("tcp://127.0.0.1:14310")
            self.stats = stats.Stats(sender=sender.send)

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

Prometheus Exporter
-------------------

The prometheus exporter provides a http metrics endpoint for the
:ref:`prometheus <prometheus-doc>` time series database to scrape,
pulling metrics from the stats components.  In our case, the stats
components will output on its default socket and the exporter is
configured to read from there by default.

.. code-block:: sh

   mite prometheus_exporter


.. _prometheus: https://prometheus.io/

InfluxDB Exporter
-----------------

The InfluxDB exporter fills the same role for InfluxDB, but pushes
rather than waiting to be scraped.  It binds to the socket the stats
component publishes its dumps on, converts each dump into InfluxDB
points, and writes them out, independently of any test process.  See
:doc:`influxdb` for configuration and the alternative of writing to
InfluxDB from within the test run itself.

.. code-block:: sh

   mite influxdb_exporter --stats-out-socket=tcp://0.0.0.0:14305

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
