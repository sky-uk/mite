# Datapools

A datapool supplies the test data for a journey.  Each time the volume
model asks for a journey to start, mite checks an item out of the
scenario's datapool and passes it to the journey. When the journey
finishes, mite checks the item back in. If the scenario has already been
removed by then, mite skips the check-in.

A datapool is any object with two async methods:

- `checkout(config)` returns a `DataPoolItem`, which has an `id` and the
  `data`. When there is nothing left to hand out, it raises
  `DataPoolExhausted`.
- `checkin(id)` is called with the item's `id` when the journey that used
  it has finished. Mite skips it if the scenario has been removed by then.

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
: Wraps an iterable, which it reads into a tuple on first use, and hands
  items out in order. `checkin` puts an item back, so the pool hands it
  out again. If every item is checked out at once, `checkout` raises a
  plain `Exception("Recyclable iterable datapool was emptied!")`, not
  `DataPoolExhausted`. Nothing in mite catches that exception. In
  `mite scenario test` it propagates out of the controller's work request
  into the runner, and the test ends with a traceback. This was observed
  with a one-item pool and a journey that was still running when a second
  was requested. The pool needs at least as many items as journeys that
  can be running at once.

`SingleRunDataPool(data_item)`
: Hands out one item, `(data_item,)`, exactly once, then raises
  `DataPoolExhausted`.  `checkin` does nothing.

`SingleRunDataPoolWrapper(data_pool)`
: Performs one `checkout` on the wrapped pool, then raises
  `DataPoolExhausted`.  Its `checkin` does nothing and does not forward
  to the wrapped pool.  `mite journey run` uses it.

When a scenario's datapool raises `DataPoolExhausted`, the scenario is
stopped; see {ref}`stopping-a-scenario` for what that means and what the
resulting log lines look like.

{doc}`plugins/db_datapool` describes database-backed pools. Mite also has
`S3IterableDataPool` and `S3RecyclableIterableDataPool`, which are not
actively supported.

(constructing-datapools)=
## Constructing datapools

The data creation example in {doc}`journeys` builds a datapool by calling
`RecyclableIterableDataPool` directly.  Mite also provides decorator
equivalents. These keep the code that builds the data in its own function
scope, so no temporary variables remain at module level.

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
scenario the same way as a directly constructed pool.
`iterable_datapool` does the same for `IterableDataPool`.

## Writing your own

Implement `checkout(config)` and `checkin(id)` as async methods, as above.
Return `DataPoolItem(id, data)` from `checkout`, with `data` a tuple, and
raise `DataPoolExhausted` (imported from `mite.datapools`) if the pool
should end the scenario.

## How to choose

- Journeys must keep running for longer than the data lasts, and items
  can be reused: `RecyclableIterableDataPool`.
- Every item must be used exactly once, for example when creating a
  precise number of users: `IterableDataPool`.
- The journey needs data for a single run only: `SingleRunDataPool`.
- The journey needs no data: use `None`.
