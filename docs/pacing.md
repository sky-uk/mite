# Pacing journeys

`mite.ensure_fixed_separation` and `mite.ensure_average_separation` pace a
journey.  Without pacing, a journey whose requests return quickly finishes
quickly, and the load it generates depends on how fast the system under
test answers.  Wrapping the work in one of these helpers makes
each pass take at least a chosen time.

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

Use `ensure_fixed_separation` when you want a synchronised burst, or when
each journey runs at a very low rate. The controller starts journeys in
batches, so journeys that start together stay in step when every pass has
the same target. That is what you want for a burst. At a low rate the
separation is long, so the default jitter is a large swing in seconds, and
with few journeys running nothing averages it out.

Use `ensure_average_separation` at higher rates. Each journey draws its
jitter independently, so the jitter averages out in the overall rate and
spreads the journeys over time instead of letting them move in step.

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
journeys run at once. The volume model does that, see {doc}`volume-model`.
The request rate follows from that number of concurrent journeys, how
long each journey takes, how many requests each makes, and any pacing.

Journeys generated from a HAR file ({doc}`har`) use
`ensure_fixed_separation` around each request, and the examples in
{doc}`otel` use `ensure_average_separation`.
