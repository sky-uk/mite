# Recorder

`mite_recorder` keeps the test data that data creation journeys create, so
that datapools can read it in later tests. It has no extra to install: it
ships with mite, outside the core framework.

```{note}
It's a plugin rather than part of mite's core because it's one way of
managing test data among many: other frameworks commonly read test data
from CSV files, a database or a service, and mite's datapools can do any of
those. mite was built with a collector, for keeping messages; the recorder
came later, for Sky ID's data creation tests, reusing the msgpack files mite
already wrote. Before 4.0 it was the core `mite recorder` command.
```

## How it works

A data creation journey sends a `data_created` message for each item it
creates, with a `name` and the `data` to keep:

```python
from mite_recorder.message_types import DATA_CREATED, PURGE_DATA

ctx.send(DATA_CREATED, name="users", data={"username": username})
```

The recorder appends each message's `data` to `<name>.msgpack` in its
directory, one msgpack value after another. A `purge_data` message with a
`name` deletes that file, so a data creation run can start afresh:

```python
ctx.send(PURGE_DATA, name="users")
```

A datapool reads the file back in a later test (see
{ref}`data-creation-scenarios` for a complete example):

```python
import msgpack

with open("recorder_data/users.msgpack", "rb") as handle:
    users = list(msgpack.Unpacker(handle, raw=False))
```

`mite cat recorder_data/users.msgpack` prints a file as JSON.

## Running it

**Alongside a distributed test**, as its own process reading from one of the
duplicator's out sockets:

```sh
mite duplicator --in-socket=tcp://0.0.0.0:14302 --out-socket=tcp://0.0.0.0:14304 --out-socket=tcp://0.0.0.0:14306
mite recorder --in-socket=tcp://duplicator:14306 --dir=/data/recorder_data
```

| Option | Default | |
|---|---|---|
| `--in-socket` | `tcp://127.0.0.1:14306` | A duplicator out socket, to read messages from; connects |
| `--dir` | `recorder_data` | Directory to write to |

The global options (`--log-level` and so on) work before or after
`recorder`, as for mite's own commands.

**In a test on this machine**, as a processor:

```sh
mite scenario test my_tests.scenarios:data_creation --processor=mite_recorder:Recorder
mite scenario test my_tests.scenarios:data_creation --processor='mite_recorder:Recorder("/data/recorder_data")'
```

**With other processors in one receiver**, as a processor too:

```sh
mite receiver --in-socket=tcp://duplicator:14303 \
    --processor=mite.processors.collector:Collector \
    --processor=mite_recorder:Recorder
```

`mite_recorder:Recorder(target_dir="recorder_data")` takes the directory
to write to.

## Migrating from 3.x

| 3.x | 4.0 |
|---|---|
| `mite recorder --recorder-socket=S --recorder-dir=D` | `mite recorder --in-socket=S --dir=D` |
| `mite scenario test ...` (recorded to `--recorder-dir`, default `recorder_data`, always) | `mite scenario test ... --processor=mite_recorder:Recorder` (only when asked) |
| `from mite.recorder import Recorder` | `from mite_recorder import Recorder` |
