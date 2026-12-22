# Datapools

## How to choose

| Need | Use |
| --- | --- |
| Journeys keep running for longer than the data lasts, and items can be reused | `RecyclableIterableDataPool` |
| Every item is used exactly once, for example to create an exact number of users | `IterableDataPool` |
| The journey needs data for a single run only | `SingleRunDataPool` |
| Stop after a set number of journeys, with data from another datapool or with none | `LimitedDataPool` |
| The journey needs no data | `None` |
| Logic that the other datapools do not cover | [Write your own](#writing-your-own) |

## How a datapool works

A datapool supplies one item of test data each time a journey starts.
Mite returns the item when the journey finishes. Mite ships four
datapools in `mite.datapools`, described below, and you can write your
own.

The core datapools cover the common use cases. Any object with a
`checkout` and a `checkin` method also works, so you can write your own.
See [Writing your own](#writing-your-own).

The item's `data` must be a tuple. Mite unpacks it into the journey's
arguments after the context. A journey `async def journey(ctx, a, b)`
needs items such as `(1, 3)`.

If the datapool in a scenario is `None`, the journey runs with no data
and takes only the context.

## The core datapools

All of these live in `mite.datapools` and subclass `DataPool`.

`IterableDataPool`
: Wraps an iterable and hands out each item once.  When the data runs
  out, `checkout` raises `DataPoolExhausted`.  `checkin` does nothing.

`RecyclableIterableDataPool`
: Hands items out in order, and `checkin` returns an item for reuse.
  Give it at least as many items as journeys running at once.

```{warning}
If every item of a `RecyclableIterableDataPool` is checked out,
`checkout` raises `UnexpectedDataPoolExhausted`. Mite does not catch it,
so `mite scenario` ends with a traceback.
Use a datapool with at least as many items as journeys running at once.
```

`SingleRunDataPool(data_item)`
: Hands out one item, `(data_item,)`, exactly once, then raises
  `DataPoolExhausted`.  `checkin` does nothing.

`LimitedDataPool(runs, data_pool=None)`
: Hands out at most `runs` items, then raises `DataPoolExhausted`. The
  items come from `data_pool`. Without one, they carry no data, so the
  journey is called with no arguments. `checkin` passes on to `data_pool`.
  `mite journey --runs` uses it.

When a scenario's datapool raises `DataPoolExhausted`, Mite stops the
scenario. See {ref}`stopping-a-scenario` for what that means and what the
resulting log lines look like.

{doc}`plugins/db_datapool` describes database-backed pools. Mite also has
`S3IterableDataPool` and `S3RecyclableIterableDataPool`. The maintainers
do not actively support them.

## Common examples

### A list of strings that Mite reuses

Each item must be a tuple. Mite unpacks the tuple into the journey's
arguments, so you wrap each string as `(name,)`.

```python
from mite.datapools import RecyclableIterableDataPool

datapool = RecyclableIterableDataPool([(f"EXAMPLE_{i}",) for i in range(1000)])
```

This pool holds 1000 items, `EXAMPLE_0` to `EXAMPLE_999`. The matching
journey signature is:

```python
async def journey(ctx, name):
```

If you leave out the tuple and use the bare string `"EXAMPLE_0"`, Mite
unpacks it into single characters. The journey then fails with a
`TypeError` because it receives too many arguments.

### A file with one item per line

```python
from mite.datapools import iterable_datapool

@iterable_datapool
def lines_datapool():
    with open("lines.txt") as handle:
        for line in handle:
            if line.strip():
                yield (line.strip(),)
```

This skips blank lines. The matching journey signature is:

```python
async def journey(ctx, line):
```

Mite uses each line once. When the file ends, the datapool raises
`DataPoolExhausted` and the scenario ends. See {ref}`stopping-a-scenario`.
A relative path such as `lines.txt` is relative to the directory where you
run `mite`.

(constructing-datapools)=
## Constructing datapools

The data creation example in {doc}`journeys` builds a datapool by calling
`RecyclableIterableDataPool` directly.  Mite also provides decorator
equivalents. Decorators keep the data-building code inside a function.

```python
import msgpack
from mite.datapools import recyclable_iterable_datapool

@recyclable_iterable_datapool
def usernames_datapool():
    usernames = []
    with open("recorder_data/users.msgpack", "rb") as handle:
        for msg in msgpack.Unpacker(handle, raw=False, use_list=False):
            usernames.append((msg["username"],))
    return usernames
```

The decorator calls the function immediately and replaces it with the
resulting datapool, so `usernames_datapool` above is a
`RecyclableIterableDataPool` instance, not a function. You pass it to a
scenario the same way as a directly constructed pool, and
`iterable_datapool` does the same for `IterableDataPool`.

## Writing your own

A datapool is any object with two async methods. Subclass `DataPool`
from `mite.datapools` and fill in both, or write the same two methods on
your own class. Inheriting is optional. Mite calls the methods like this:

| Method | Mite calls it with | Returns | Raises |
| --- | --- | --- | --- |
| `async checkout(config)` | the keyword `config=` | `DataPoolItem(id, data)` | `DataPoolExhausted` when the pool will never have data again |
| `async checkin(item_id)` | the item's `id`, as a positional argument | nothing | |

- `data` must be a tuple. See [How a datapool works](#how-a-datapool-works).
- The `checkout` parameter must be named `config`, because Mite passes it
  by keyword.
- Import `DataPoolItem` and `DataPoolExhausted` from `mite.datapools`.
- `DataPoolExhausted` ends the scenario. It is a `BaseException`, so an
  `except Exception` in your pool does not catch it.
- A recyclable pool that runs out should raise `UnexpectedDataPoolExhausted`,
  imported from `mite.datapools`, so the run fails with a traceback instead of
  ending the scenario quietly.
- Mite calls `checkin` when the journey that used the item has finished.
  Mite skips it if the scenario has been removed by then.

This skeleton shows where each part goes:

```python
from mite.datapools import DataPool, DataPoolExhausted, DataPoolItem


class MyDataPool(DataPool):
    async def checkout(self, config):
        """Return a DataPoolItem(id, data), where data is a tuple."""
        # Return DataPoolItem(...) while you have data.
        # Raise DataPoolExhausted() when you will never have data again.
        raise NotImplementedError

    async def checkin(self, item_id):
        """Take back the item with this id."""
        raise NotImplementedError
```

`DBIterableDataPool` follows the same two-method contract, so you can read
its source as an example. {doc}`plugins/db_datapool` describes it.

### Testing your datapool

Call `checkout` directly to see what your pool returns:

```python
import asyncio

pool = MyDataPool()
print(asyncio.run(pool.checkout(config={})))
```
