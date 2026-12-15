# Datapools

Read this page after the tutorial, when you need to choose or write a
datapool.

## How to choose

| Need | Use |
| --- | --- |
| Journeys keep running for longer than the data lasts, and items can be reused | `RecyclableIterableDataPool` |
| Every item is used exactly once, for example to create an exact number of users | `IterableDataPool` |
| The journey needs data for a single run only | `SingleRunDataPool` |
| The journey needs no data | `None` |

## How a datapool works

A datapool supplies one item of test data each time a journey starts.
Mite returns the item when the journey finishes. Mite ships four
datapools in `mite.datapools`, described below, and you can write your
own.

The item's `data` must be a tuple. Mite unpacks it into the journey's
arguments after the context. A journey `async def journey(ctx, a, b)`
needs items such as `(1, 3)`.

If the datapool in a scenario is `None`, the journey runs with no data
and takes only the context.

## The core datapools

All of these live in `mite.datapools`.

`IterableDataPool`
: Wraps an iterable and hands out each item once.  When the data runs
  out, `checkout` raises `DataPoolExhausted`.  `checkin` does nothing.

`RecyclableIterableDataPool`
: Hands items out in order, and `checkin` returns an item for reuse.
  Give it at least as many items as journeys running at once.

```{warning}
If every item of a `RecyclableIterableDataPool` is checked out,
`checkout` raises a plain `Exception`, not `DataPoolExhausted`. Mite does
not catch it, so `mite scenario test` ends with a traceback.
```

`SingleRunDataPool(data_item)`
: Hands out one item, `(data_item,)`, exactly once, then raises
  `DataPoolExhausted`.  `checkin` does nothing.

`SingleRunDataPoolWrapper(data_pool)`
: Performs one `checkout` on the wrapped pool, then raises
  `DataPoolExhausted`.  Its `checkin` does nothing and does not forward
  to the wrapped pool.  `mite journey run` uses it.

When a scenario's datapool raises `DataPoolExhausted`, the scenario is
stopped. See {ref}`stopping-a-scenario` for what that means and what the
resulting log lines look like.

{doc}`plugins/db_datapool` describes database-backed pools. Mite also has
`S3IterableDataPool` and `S3RecyclableIterableDataPool`. The maintainers
do not actively support them.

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

A datapool is any object with two async methods:

- `checkout(config)` returns a `DataPoolItem(id, data)`, with `data` a
  tuple. When there is nothing left to hand out, it raises
  `DataPoolExhausted`, imported from `mite.datapools`. This ends the
  scenario.
- `checkin(id)` is called with the item's `id` when the journey that used
  it has finished. Mite skips it if the scenario has been removed by then.
