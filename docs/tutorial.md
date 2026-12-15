# Your first scenario

Scenarios are a combination of 3 things, a set of journeys to run, a
datapool to provide test data for the journey (if applicable), and a
volume model.

This page builds one small module, `my_first_test.py`, a piece at a time,
and then runs it. Save the pieces together in one file. The complete file
is at the end of the Scenario section.

## Journeys

Journeys are async python functions, and are where you put the logic of
what you're trying to achieve.  Below is a simple example:

```python
import asyncio

async def journey(ctx, arg1, arg2):
    async with ctx.transaction('test1'):
        ctx.send('test_message', content=ctx.config.get('test_msg', 'Not set'), sum=arg1 + arg2)
        await asyncio.sleep(0.5)
```

This journey just sends a log message to be collected by the framework
and waits for half a second.  This journey takes 3 arguments, a context
and two numbers (which will be supplied by the datapool, see below).

### Context

```{important}
The context is important for every journey.  It provides a number of
useful methods for timing/naming of transactions, sending messages and
defaults to including http functionality from httpperf.  Functionality can
be included in the journey by attaching it to the context.

In the above example we see an example of naming a transaction `async
with ctx.transaction('test1'):`.  This will capture timing for the
indented block.

We also see that the config is attached to the context with
`ctx.config.get('test_msg', 'Not set')` and in this case, the value of
that config value is sent to the log collector with
`ctx.send('test_message', content=ctx.config.get('test_msg', 'Not set'))`
```

## Datapools

To feed data into your test journey, you'll need a datapool, an object
that hands out one item of test data per journey. The journey above
expects two arguments, so each item is a tuple of two numbers. We use a
`RecyclableIterableDataPool`. It hands items out and takes them back
when the journey finishes.

```python
from mite.datapools import RecyclableIterableDataPool

datapool = RecyclableIterableDataPool([(i, i + 2) for i in range(5000)])
```

{doc}`datapools` covers the other datapool types, the decorator forms,
and how to write your own.

## Volume model

A volume model defines how many instances of the journey should be
running during a window of time.  The window is defined as a start and an end
time (measured in seconds since the beginning of the test), which will be
fed to the model by the framework. The volume model can also raise
`StopVolumeModel` to tell mite to stop starting journeys for a scenario.

Mite provides a small DSL for volume models that does this for you. For
this example we keep one journey running at a time for five seconds, then
stop. The `tps` value is the number of journeys the model asks to have
running at once, not a start rate.

```python
from mite.volume_model import Constant

volumemodel = Constant(tps=1, duration=5)
```

A plain function such as `lambda start, end: 10` never stops by itself.
{doc}`volume-model` describes the full DSL and how scenarios end.

## Scenario

We now need to package the journey, datapool and volume model into a
scenario.  This is a simple as defining a function which returns
a list of triplets of (journey name, datapool, volumemodel).

```python
def scenario():
    return [
        ['my_first_test:journey', datapool, volumemodel],
    ]
```

The journey name should be a string with two parts separated by a
colon.  The first part is the name of a python module that is
importable; the second is the name of a journey (an async function)
within that module.  It is necessary to specify this as a string, rather
than as a python object, because the journey will be executed in a
different python process than the scenario function is.  Thus, we need a
name for the journey that allows any python process to find it.

The volume model and data pool, on the other hand, are only used in the
python process where the scenario function runs.  They are both python
objects.

Putting it together, `my_first_test.py` is:

```python
import asyncio

from mite.datapools import RecyclableIterableDataPool
from mite.volume_model import Constant


async def journey(ctx, arg1, arg2):
    async with ctx.transaction('test1'):
        ctx.send('test_message', content=ctx.config.get('test_msg', 'Not set'), sum=arg1 + arg2)
        await asyncio.sleep(0.5)


datapool = RecyclableIterableDataPool([(i, i + 2) for i in range(5000)])

volumemodel = Constant(tps=1, duration=5)


def scenario():
    return [
        ['my_first_test:journey', datapool, volumemodel],
    ]
```

## Testing the journey

Before running the scenario, we should test the journey in isolation as
a scenario can be made up of multiple journeys.  This can be done with
the `mite journey test` command.  We just need to pass the name of the
journey and the datapool it requires:

```sh
MITE_CONF_test_msg="Hello from mite" mite journey test my_first_test:journey my_first_test:datapool
```

Run these from the directory containing `my_first_test.py`. Mite
imports the module from the current directory, so `PYTHONPATH=.` is not
needed.

`journey test` runs until you stop it. Its volume comes from its
`--volume` option, not from your volume model, and nothing bounds it.
Press Ctrl-C to stop it. You will see a `KeyboardInterrupt` traceback,
which is expected. The same happens with any unbounded scenario.

If something goes wrong, adding the `--debugging` flag to this command
will drop excution into a debug session. The choice of debugger used can be
managed by setting the [`PYTHONBREAKPOINT` environment variable](https://www.python.org/dev/peps/pep-0553/#environment-variable)
before running mite. Python's built-in [pdb](https://docs.python.org/3/library/pdb.html)
debugger is invoked by default, but this can be changed to use, say, the
[ipdb debugger](https://github.com/gotcha/ipdb):

```
pip install ipdb
export PYTHONBREAKPOINT=ipdb.set_trace
export PYTHONPOSTMORTEM=ipdb.post_mortem
```

`PYTHONPOSTMORTEM` is a mite-specific extension to [PEP
553](https://www.python.org/dev/peps/pep-0553/) which defines the
`PYTHONBREAKPOINT` functionality.

For the full set of ways to supply configuration, see {doc}`config`.

## Run the scenario

In order to run the finished scenario locally, which will include all
the necessary fixtures, run the following command:

```sh
MITE_CONF_test_msg="Hello from mite" mite scenario test my_first_test:scenario
```

A local run creates a `collector_data/` directory in the current
directory, holding the raw log lines the journeys produced. Read them with
`mite cat collector_data/current`. A `recorder_data/` directory appears
beside it. If you run mite inside a git repository, you can commit these
folders by mistake, so add both to your `.gitignore`. See {ref}`collector-component` for the file layout.

To scale this up across machines, see {doc}`design-deployment`.

To use a run as a pass/fail check with a summary report, for example in
CI, see {doc}`benchmark`.

The scenario above is bounded, so this run ends by itself a few seconds
after the volume model finishes. Log lines saying `Removed scenario`
are normal, see {ref}`stopping-a-scenario`.

## Next steps

- {doc}`datapools` covers the datapool types and what they do when empty.
- {doc}`volume-model` covers shaping load and stopping a scenario.
- {doc}`pacing` covers controlling how often each journey repeats.
- {doc}`config` covers supplying configuration to journeys.
