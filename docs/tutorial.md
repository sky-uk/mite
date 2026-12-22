# Your first scenario

This page builds and runs one small test, `my_first_test.py`. A scenario
has three parts:

- A journey is an async Python function that does the work of the test.
- A datapool hands each journey one item of test data.
- A volume model says how many journeys should be running at a time.

Save the pieces together in one file. The complete file is at the end of
the Scenario section.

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
useful methods for timing/naming of transactions and sending messages.
Integrations such as HTTP (`ctx.http`, from `httpperf` via the `http`
extra) attach themselves to the context when their package is installed.
Functionality can be included in the journey by attaching it to the
context.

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

A volume model is a function that takes a start and end time in seconds
and returns how many journeys should be running. Mite calls it once per
period, one second by default.

`mite.volume_model` has ready-made volume models. `Constant(tps=1,
duration=5)` keeps one journey running for five seconds, then stops.
Despite its name, `tps` is the number of journeys running at once, not a
rate.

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
the `mite journey` command.  We just need to pass the name of the
journey and the datapool it requires:

```sh
MITE_CONF_test_msg="Hello from mite" mite journey test my_first_test:journey my_first_test:datapool
```

Run these from the directory containing `my_first_test.py`. Mite
imports the module from the current directory, so `PYTHONPATH=.` is not
needed.

```{note}
`journey test` runs until you press Ctrl-C. It uses `--volume`, not your
volume model. A `KeyboardInterrupt` traceback on exit is expected.
```

### How many journeys run

Two options control how many journeys `mite journey` runs, and they combine:

| Option | Answers | Default |
|---|---|---|
| `--volume=N` | how many journeys run **at once** | 1 |
| `--runs=N` | how many run **in all**, then the test stops | until you stop it (Ctrl+C), or the datapool runs out |

| Command | What runs |
|---|---|
| `mite journey my_tests.journeys:checkout my_tests.datapools:users` | 1 at a time, until stopped or the datapool runs out |
| `mite journey my_tests.journeys:health_check --runs=1` | once, for a journey that takes no data |
| `mite journey my_tests.journeys:checkout my_tests.datapools:users --runs=1` | once, with the datapool's first item |
| `mite journey my_tests.journeys:checkout my_tests.datapools:users --volume=5` | 5 at a time, until stopped or the datapool runs out |
| `mite journey my_tests.journeys:checkout my_tests.datapools:users --volume=5 --runs=100` | 100 in all, 5 at a time |

If the datapool runs out before `--runs` is reached, the test stops then.
A journey without a datapool is called with no data, so `--runs` is how to
stop it without Ctrl+C. Both values must be at least 1.

These are for testing one journey. A scenario sets how many of each journey
run, and for how long, with its volume models (see {doc}`volume-model`).

### Debugging a journey

If something goes wrong, adding the `--debugging` flag to this command
will drop execution into a debug session; with `--runs=1`, it runs the journey
just once. The choice of debugger used can be
managed by setting the [`PYTHONBREAKPOINT` environment variable](https://www.python.org/dev/peps/pep-0553/#environment-variable)
will drop execution into a debug session. The choice of debugger used can be
managed by setting the
[`PYTHONBREAKPOINT` environment variable](https://www.python.org/dev/peps/pep-0553/#environment-variable)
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

The scenario is bounded, so the run ends by itself. A log line
saying a scenario was `removed from the active scenarios` is normal and not
an error, see {ref}`stopping-a-scenario`.

The run writes raw logs to `collector_data/`, which you can read with
`mite cat collector_data/current`, and creates `recorder_data/`. Add both
folders to your `.gitignore`, see {ref}`collector-component`.

To scale this up across machines, see {doc}`design-deployment`.

To use a run as a pass/fail check with a summary report, for example in
CI, see {doc}`benchmark`.

## Next steps

- {doc}`datapools` lists the datapool types and what they do when empty.
- {doc}`volume-model` explains shaping load and stopping a scenario.
- {doc}`pacing` shows how to control how often each journey repeats.
- {doc}`config` describes how to supply configuration to journeys.
