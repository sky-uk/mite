# Pacing journeys

Read this page when a journey finishes too fast and its request rate
depends on how fast the server responds.

`mite.ensure_fixed_separation` and `mite.ensure_average_separation` pace a
journey.  Without pacing, a journey whose requests return quickly finishes
quickly, and the load it generates depends on how fast the system under
test answers.  Wrapping the work in one of these helpers makes
each pass take at least a chosen time.  A pass is one run through the
`async with` block.

They are async context managers, often called "decorators" although they
are not decorators. Use them with `async with`:

```python
from mite import ensure_fixed_separation

async def journey(ctx):
    async with ensure_fixed_separation(1.0):
        async with ctx.transaction("Get page"):
            await do_the_work(ctx)
```

The helper works like this:

- The separation is measured from entry to the block.
- On exit, the helper sleeps for whatever remains of the target time.
- If the block took longer than the target, there is no pause.

## Fixed or average

`ensure_fixed_separation(separation)` aims for exactly `separation`
seconds on every pass.

`ensure_average_separation(mean_separation, plus_minus=None)` draws a new
target on every pass, `mean_separation` plus or minus a uniform random
amount of up to `plus_minus`. The default `plus_minus` is a quarter of
the mean, so a mean of 10 seconds gives targets between 7.5 and 12.5
seconds. Pass a smaller `plus_minus` to narrow that range. Only this
helper takes `plus_minus`.

Use `ensure_fixed_separation` when you want a synchronised burst. Also use
it when each journey runs at a low rate, for example with a separation of
60 seconds. The controller starts journeys in batches. Journeys that start
together stay in step when every pass has the same target, which is what
you want for a burst. At a low rate `ensure_average_separation` would
add large variation. With a mean of 60 seconds, its default `plus_minus`
moves each pass by up to 15 seconds. With few journeys running, nothing
averages that variation out.

Use `ensure_average_separation` at higher rates. The jitter averages out
in the overall rate. Because each journey draws its jitter independently,
the journeys also spread out over time instead of moving in step.

```{tip}
At a low rate, the default `plus_minus` of `ensure_average_separation`
can add noticeable jitter. To avoid it, use a smaller `plus_minus` with
that helper, or use `ensure_fixed_separation` instead.
```

```python
from mite import ensure_average_separation

async def journey(ctx):
    async with ensure_average_separation(5, plus_minus=1):
        await do_the_work(ctx)
```

## What pacing does not do

Pacing applies to one journey instance.  It does not set how many
journeys run at once. The volume model does that. See {doc}`volume-model`.
The request rate depends on four things. These are the number of journeys
running at once, how long each journey takes, how many requests each
makes, and any pacing.

Journeys that `mite convert` generates from a HAR file ({doc}`convert`) use
`ensure_fixed_separation` around each request, and the examples in
{doc}`otel` use `ensure_average_separation`.
