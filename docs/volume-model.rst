==========================
Volume model specification
==========================

A mite volume model should be a callable accepting two arguments, the
start and end times (in seconds).  It should return an integer,
indicating the number of journeys to have running during this
interval.  Mite compares it with the journeys already running and starts
only enough to fill the gap.  There are several ways to specify the
volume model for a scenario.

The simplest is by using an anonymous (lambda) function:

.. code-block:: python

   lambda start, end: 10

More complex named functions can also be used.

Mite also provides a simple DSL for specifying volume models, in the
``mite.volume_model`` module.  The components of the DSL are:

``Nothing(duration=1)``
   Zero journeys for the specified duration

``Constant(tps=1, duration=10)``
   A constant number of journeys running at once for the specified
   duration.  ``tps`` is that number, despite the name.

``Ramp(duration=10)``
   A smooth (linear) transition between the two volume model components
   on either side of the ramp term.  If the ramp appears between two
   components, then the from and to values are automatically computed to
   match those.  If the ramp is the first component in a chain, then
   pass the ``frm`` argument in addition to ``duration``; if it is the
   last in a chain pass the ``to`` argument.

You can combine pieces of this DSL using the addition operator.  For
example, here is a volume model which runs an initial 1-minute warm-up
period, followed by an hour-long trapezoidal load pattern (ramp up for 5
minutes, maintain for 50 minutes, ramp down for 5 minutes):

.. code-block:: python

   from mite.volume_model import Constant, Ramp

   volume_model = Constant(tps=1, duration=60) + Ramp(duration=300) + \
       Constant(tps=1000, duration=50) + Ramp(duration=300, to=0)

.. _stopping-a-scenario:

Stopping a scenario
-------------------

Seeing ``Removed scenario`` in the log is normal and does not cancel
journeys that are running.

The controller logs these lines from ``mite/scenario.py``.

.. list-table::
   :header-rows: 1
   :widths: 35 30 35

   * - Log line
     - Means
     - Does NOT mean
   * - ``Removed scenario N because volume model raised StopVolumeModel``
     - The volume model has finished. Mite will start no more journeys
       for scenario N.
     - Running journeys were cancelled, or the test has ended.
   * - ``All scenarios have been removed from scenario tracker``
     - No scenario is left that can start new journeys, because of the
       volume model.
     - The test has ended. Journeys may still be running.
   * - ``Removed scenario N because data pool exhausted``
     - The scenario's datapool raised ``DataPoolExhausted``. Mite will
       start no more journeys for scenario N.
     - Running journeys were cancelled, or the test has ended.
   * - ``All scenarios removed from scenario tracker``
     - No scenario is left that can start new journeys, because of the
       data pool.
     - The test has ended. Journeys may still be running.

In these lines ``N`` stands for the scenario id, which the log shows as
a number.  Ids start at 1 in the order of the scenario list, so you may
see ``Removed scenario 1 because volume model raised StopVolumeModel``.

The volume model line appears at the next period boundary after the
model finishes.  The controller uses a period of one second by default,
so the line can lag by up to one period.  The datapool line appears on
the first checkout attempt after the last item was handed out, so the
last journeys may still be running when you see it.

"Removed" only means that the controller will schedule no more journeys
for that scenario.  Journeys already running finish.  The test ends when
no scenario is active and no runner is still active, as checked by the
controller's ``should_stop``.

A scenario is removed for one of two causes.  Either the volume model
raises ``StopVolumeModel``, or the datapool raises ``DataPoolExhausted``.
There are three ways to configure an ending.

``StopVolumeModel``
   The volume model raises it.  The DSL does this itself.  A component
   such as ``Constant(tps=1, duration=10)`` raises it once the time passes
   its duration, so a model built from the DSL is bounded.  A plain
   ``lambda start, end: 10`` never stops.

``DataPoolExhausted``
   ``IterableDataPool``, ``SingleRunDataPool`` and
   ``SingleRunDataPoolWrapper`` raise it when they have no data left.
   See :doc:`datapools`.

``oneshot_vm``
   A helper that ends a scenario by raising ``StopVolumeModel``.
   Combined with a single-run datapool, it runs exactly one journey.
   ``mite.volume_model.oneshot_vm(when=-1, stop_scenario=False)`` returns
   1 the first time it is called with a start time greater than ``when``
   seconds.  On every other call it raises ``StopVolumeModel`` if it has
   already returned 1 or if ``stop_scenario=True``, and otherwise returns
   0.  With the default ``stop_scenario=False`` it returns 0 until
   ``when`` has passed and raises after the 1.  With ``stop_scenario=True``
   it raises on any call that is not the one returning 1, including calls
   before ``when``.  Its docstring says that running exactly one journey
   needs it to be combined with a single-run datapool.  ``mite journey
   run`` does this.  It uses ``oneshot_vm(stop_scenario=True)`` with the
   datapool you give it wrapped in ``SingleRunDataPoolWrapper``, or no
   datapool if you give none.
