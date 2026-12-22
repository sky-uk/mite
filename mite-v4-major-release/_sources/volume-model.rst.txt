==========================
Volume model specification
==========================

Most tests only need the DSL below.  If a test ended unexpectedly, read
:ref:`stopping-a-scenario`.

A mite volume model should be a callable accepting two arguments, the
start and end times (in seconds).  It should return an integer,
indicating the number of journeys to have running during this
interval.  Mite compares it with the journeys already running and starts
only enough to fill the gap.  There are several ways to specify the
volume model for a scenario.

The simplest is by using an anonymous (lambda) function:

.. code-block:: python

   lambda start, end: 10

This one-line Python function takes the start and end times and always
returns 10, so Mite keeps ten journeys running for the whole test and
never stops.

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

A scenario stops getting new journeys when its volume model or its
datapool says it is finished.  The test ends when every scenario has
finished and every running journey has returned.  Seeing
a scenario ``removed from the active scenarios`` in the log is normal and
does not cancel journeys that are running.

How a scenario ends
~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 20 45 35

   * - Way
     - What you do
     - Ends when
   * - Volume model
     - Use the DSL, such as ``Constant`` or ``Ramp``, or raise
       ``StopVolumeModel`` from your own model.
     - The duration of the model passes.  A plain
       ``lambda start, end: 10`` never stops.
   * - Datapool
     - Use ``IterableDataPool``, ``SingleRunDataPool`` or
       ``LimitedDataPool``.  See :doc:`datapools`.
     - The pool has no data left and raises ``DataPoolExhausted``.
   * - ``oneshot_vm``
     - Use ``oneshot_vm(...)`` as the volume model.
     - It returns 1 once and then raises ``StopVolumeModel``.
       ``mite journey`` doesn't use it.  ``--runs`` stops a journey with
       ``LimitedDataPool``.  See :ref:`oneshot-vm`.

A scenario is removed for one of two causes, ``StopVolumeModel`` or
``DataPoolExhausted``.  ``oneshot_vm`` ends a scenario by raising
``StopVolumeModel``.

Reading the log
~~~~~~~~~~~~~~~

Mite logs these lines at INFO level.

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Log line
     - Means
   * - ``Scenario N (my_first_test:journey) removed from the active scenarios because its volume model finished (StopVolumeModel).``
     - The volume model has finished. Mite will start no more journeys
       for scenario N.
   * - ``Scenario N (my_first_test:journey) removed from the active scenarios because its datapool is exhausted (DataPoolExhausted).``
     - The scenario's datapool raised ``DataPoolExhausted``. Mite will
       start no more journeys for scenario N.
   * - ``No active scenarios left.``
     - The last scenario was removed. Mite starts no more journeys.

"Removed" means Mite starts no more journeys for that scenario.  Running
journeys finish.  The test ends when no scenario and no runner is left.
``N`` is the scenario id, starting at 1.  The text in parentheses is the
journey spec of the scenario, for example
``Scenario 1 (my_first_test:journey) removed from the active scenarios because its volume model finished (StopVolumeModel).``

.. note::

   The volume model line appears at the next period boundary after the
   model finishes.  Mite asks the volume model for a new value every
   period, one second by default, so the line can lag by up to one
   period.  The datapool line appears on the first checkout attempt
   after the last item was handed out, so the last journeys may still
   be running when you see it.

.. _oneshot-vm:

oneshot_vm in detail
~~~~~~~~~~~~~~~~~~~~

``mite.volume_model.oneshot_vm(when=-1, stop_scenario=False)`` is a
volume model that runs one journey.

- It returns 1 once, the first time it is called with a start time
  greater than ``when`` seconds.
- After that it raises ``StopVolumeModel``.
- With the default ``stop_scenario=False`` it returns 0 until ``when``
  has passed.
- With ``stop_scenario=True`` it raises on any call that is not the one
  returning 1, including calls before ``when``.
- For exactly one journey, combine it with a single-run datapool.
- ``mite journey`` does not use it.  ``--runs=1`` wraps the datapool you
  give it in ``LimitedDataPool``, or uses no data if you give none.
