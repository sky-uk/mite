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

A scenario stops getting new journeys when its volume model or its
datapool says it is finished.  The test ends when no scenario is left and
no runner is still active, as checked by the controller's
``should_stop``.  Seeing ``Removed scenario`` in the log is normal and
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
       ``SingleRunDataPoolWrapper``.  See :doc:`datapools`.
     - The pool has no data left and raises ``DataPoolExhausted``.
   * - ``oneshot_vm``
     - Use ``oneshot_vm(...)`` as the volume model.
     - It returns 1 once and then raises ``StopVolumeModel``.
       ``mite journey run`` uses it.  See :ref:`oneshot-vm`.

A scenario is removed for one of two causes, ``StopVolumeModel`` or
``DataPoolExhausted``, and ``oneshot_vm`` is a helper that ends a
scenario by raising ``StopVolumeModel``.

Reading the log
~~~~~~~~~~~~~~~

The controller logs these lines from ``mite/scenario.py``.

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Log line
     - Means
   * - ``Removed scenario N because volume model raised StopVolumeModel``
     - The volume model has finished. Mite will start no more journeys
       for scenario N.
   * - ``All scenarios have been removed from scenario tracker``
     - No scenario is left that can start new journeys, because of the
       volume model.
   * - ``Removed scenario N because data pool exhausted``
     - The scenario's datapool raised ``DataPoolExhausted``. Mite will
       start no more journeys for scenario N.
   * - ``All scenarios removed from scenario tracker``
     - No scenario is left that can start new journeys, because of the
       data pool.

"Removed" only means that mite will start no more journeys for that
scenario.  Journeys already running finish.  The two "All scenarios"
lines mean the same for the last scenario.  They do not mean that the
test has ended or that journeys have stopped running.

In these lines ``N`` stands for the scenario id, which the log shows as
a number.  Ids start at 1 in the order of the scenario list, so you may
see ``Removed scenario 1 because volume model raised StopVolumeModel``.

.. note::

   The volume model line appears at the next period boundary after the
   model finishes.  The controller uses a period of one second by
   default, so the line can lag by up to one period.  The datapool line
   appears on the first checkout attempt after the last item was handed
   out, so the last journeys may still be running when you see it.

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
- For exactly one journey, combine it with a single-run datapool.  Its
  docstring says so.
- ``mite journey run`` does this.  It uses
  ``oneshot_vm(stop_scenario=True)`` with the datapool you give it
  wrapped in ``SingleRunDataPoolWrapper``, or no datapool if you give
  none.
