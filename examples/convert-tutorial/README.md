# Tutorial: turn a recording into a mite load test

This tutorial walks through `mite convert` from start to finish against a
small demo shop that runs on your machine. You will:

1. Record a sign-in journey as a HAR and convert it to a `mite_http` journey.
2. Run it once, see it fail on purpose, then run it under load.
3. Convert a Playwright codegen script to a `mite_playwright` journey that
   drives a real browser, and run it.
4. Check the converter's error messages and run the automated tests.

The demo shop and the Playwright script are in this folder. It takes about
20 minutes.

## What you need

- macOS or Linux, Python 3.11+, [`uv`](https://docs.astral.sh/uv/)
- A checkout of `mite`

## 0. Set up a scratch folder

You work in a scratch folder outside the repository, so nothing you
record ends up committed, with its own Python environment holding mite
and Playwright. Run these lines one at a time, in one terminal, and stop
at the first one that prints an error.

First, from this folder in your mite checkout, remember where the
checkout is. Every later command uses `$MITE`, so this saves typing the
path:

```console
cd path/to/mite/examples/convert-tutorial   # wherever your checkout is
export MITE=$(git rev-parse --show-toplevel)
ls "$MITE/pyproject.toml"
```

The `ls` must print the path of `pyproject.toml`. `$MITE` is set only in
this terminal; in a new terminal, run the `export` line again from this
folder.

Then make the scratch folder, copy the two files into it, and create and
activate its environment:

```console
mkdir -p ~/convert-tutorial && cd ~/convert-tutorial
cp "$MITE/examples/convert-tutorial/demo_site.py" "$MITE/examples/convert-tutorial/codegen.py" .
uv venv -p 3.12 .venv
source .venv/bin/activate
```

Install mite and Playwright into it, then the browser that Playwright
drives:

```console
uv pip install -e "$MITE[http,playwright]"
hash -r
python -m playwright install chromium
python -c "import playwright, mite_http; print('ready')"
```

The last line must print `ready`; don't go on until it does.

- `uv pip install` installs into the active environment, `.venv`.
  `http` runs the converted HAR journeys; `playwright` records and runs
  the browser journeys.
- `hash -r` makes the shell forget commands it found before activating,
  such as a `playwright` from another Python.
- `python -m playwright` runs the Playwright of this environment, so the
  browser it installs is the one this Playwright needs.

If `ready` doesn't print:

| Error | Cause | Fix |
|---|---|---|
| `uv pip install` says the path doesn't exist | `$MITE` is empty or wrong | Run the `export MITE=...` step again in this terminal |
| `No module named 'playwright'` or `'mite_http'` | The install didn't run, or ran into another environment | `source .venv/bin/activate`, then the install lines again |

Every terminal you use for this tutorial needs the environment: run
`cd ~/convert-tutorial && source .venv/bin/activate` in it first. That
includes the one for the demo shop.

The first `mite` command may print a few `SyntaxWarning` lines from the
`docopt` package. They are harmless; ignore them.

## 1. Start the demo shop

[`demo_site.py`](demo_site.py) has a home page, a sign-in form that
redirects to the basket and sets a session cookie, and a basket page that
loads its items from a JSON API with JavaScript. The password is
`s3cret-pass`.

Run it in a second terminal and leave it running. It prints every request
it gets, which is handy for seeing what a journey does:

```console
cd ~/convert-tutorial && source .venv/bin/activate
python demo_site.py
```

Open <http://127.0.0.1:8000/> and sign in with any email and the password
`s3cret-pass` to see the journey you are about to record.

## 2. The journey as a Playwright script

[`codegen.py`](codegen.py) is exactly the shape that
`playwright codegen --target python-async` writes: it opens the shop,
signs in, checks the basket shows 2 items, and goes back to the home page.
You can use it as is instead of recording by hand.

To record your own instead, run the line below, click through the shop in
the window that opens, then close it. Codegen writes the script when you
close the browser:

```console
python -m playwright codegen --target python-async -o codegen.py http://127.0.0.1:8000/
```

Check that the script runs: `python codegen.py` opens a browser, signs in
and closes again.

## Part A: HAR to `mite_http`

### The idea

A browser visiting a site sends a series of HTTP requests: the page, the
sign-in form, the API calls its JavaScript makes. A **HAR** ("HTTP
Archive") file is a recording of those requests and their responses, in
JSON.

`mite convert` reads a HAR and writes a Python file with a **`mite_http`
journey**: a function that sends the same requests again, in the same
order, and checks each response has the status code that was recorded.
mite can then run many copies of that function at once to put load on the
site.

```text
 you use the site        mite convert             mite runs it
 in a browser    ──►  shop.har  ──►  shop_journey.py  ──►  many copies,
 (recorded)           (requests)     (a journey)            repeated
```

There is no browser at replay time: only the HTTP requests are sent. That
makes a `mite_http` journey cheap, so one machine can run hundreds of
copies. The price is that nothing runs the page's JavaScript; the journey
sends the API calls the JavaScript made during the recording, as recorded.

The steps:

| Step | You do | You get |
|---|---|---|
| A1 | Record the journey | `shop.har` |
| A2 | Ask which hosts are in it | A list of hosts; nothing written |
| A3 | Convert, keeping the shop's host | `shop_journey.py` |
| A4 | Run it once with the password | A pass: 6 requests, 0 errors |
| A5 | Run it with a wrong password | A fail, to see what one looks like |
| A6 | Run it under load | About 50 requests in 10 seconds |
| A7 | Convert two recordings together | Two journeys in one file |

### A1. Record a HAR

**Why:** the converter needs a recording of the journey you want to test.

You can save a HAR from Chrome DevTools: open the Network tab, tick
"Preserve log", use the site, then right-click the request list and choose
"Save all as HAR (sanitized)". Here we let Playwright record it instead,
because a script gives the same recording every time.

Playwright records a HAR when you pass `record_har_path` to
`browser.new_context()`. Make a copy of `codegen.py` called
`record_har.py`, and change two lines in it:

```python
# before
browser = await playwright.chromium.launch(headless=False)
context = await browser.new_context()

# after
browser = await playwright.chromium.launch(headless=True)
context = await browser.new_context(record_har_path="shop.har")
```

`headless=True` only hides the browser window. Or make both changes with
one command:

```console
sed -e 's/browser.new_context()/browser.new_context(record_har_path="shop.har")/' \
    -e 's/headless=False/headless=True/' codegen.py > record_har.py
```

Run it, with the demo shop still running:

```console
python record_har.py
ls -l shop.har
```

**What you see:** the shop's terminal prints the six requests the browser
sent, and `shop.har` appears (about 13 KB). Playwright writes the file
when the script closes the context, so it only exists once the script
ends.

**Good to know:** keep the `.har` name. Playwright zips the recording if
the name ends in `.zip`, and the converter can't read that. The HAR holds
the password you typed in the clear, so don't share or commit it.

### A2. List the hosts

**Why:** a real page talks to many hosts: the site itself, but also
analytics, ads, fonts and chat widgets. You must not send load to hosts
you don't own, so the converter makes you name the hosts to keep, with
`--allow-host`. If you leave the option out, it writes nothing and lists
the hosts in the recording, so you can choose.

```console
$ mite convert shop.har shop_journey.py
mite: no --allow-host given; nothing was written

Hosts in shop.har (request counts, 0 static assets not counted):
      6  127.0.0.1:8000

Choose the hosts you want to test, for example: mite convert --allow-host=127.0.0.1:8000 shop.har shop_journey.py
```

**What it means:** the demo shop is the only host, with 6 requests. On a
real site you would see a longer list and keep only your own hosts, for
example `--allow-host='*.myshop.com'`. "Static assets" are images, CSS,
scripts and fonts; the converter leaves them out by default because they
usually come from a CDN, not from the system you are testing.

### A3. Convert

**Why:** this writes the journey.

```console
$ mite convert --allow-host=127.0.0.1:8000 shop.har shop_journey.py
Wrote 5 requests in 1 journey to shop_journey.py.
Check it for credentials before you share or commit it.
```

**Why 5 requests and not 6?** The recording has six requests, but two of
them are one step for the user:

| # | Recorded request | In the journey |
|---|---|---|
| 1 | `GET /` | Step 1 |
| 2 | `GET /login` | Step 2 |
| 3 | `POST /login`, answered `302` "go to `/basket`" | Step 3, which follows the redirect and expects `200` |
| 4 | `GET /basket` | Part of step 3: the redirect it followed |
| 5 | `GET /api/basket` (sent by the page's JavaScript) | Step 4 |
| 6 | `GET /` | Step 5 |

A 302 is the server saying "go to this other page". The browser followed
it automatically, so the HAR shows two requests. The journey sends
`POST /login` and lets mite's HTTP client follow the redirect the same
way, so `/basket` is still requested at replay. It just isn't a step of
its own. That is why the run in A4 shows 6 requests for 5 steps.

Now open `shop_journey.py`. From top to bottom:

1. **A comment header** saying what was kept and dropped, which config
   values to set, and how to run the file.
2. **Load settings** you edit by hand:

   ```python
   SEPARATION_S = 1  # minimum seconds each request takes
   DURATION_S = 300
   # Copies of each journey running at once; each copy repeats its
   # requests until DURATION_S ends.
   JOURNEYS = 1
   ```

3. **The journey**, `journey_c0`, with one block per step. This is step 3:

   ```python
   async with ensure_fixed_separation(SEPARATION_S):
       async with ctx.transaction('Page 1 | POST 127.0.0.1:8000/login'):
           resp = await ctx.http.post(
               'http://127.0.0.1:8000/login',
               headers={...},
               data='email=' + quote(_config(ctx, 'email'), safe="") + '&password=' + quote(_config(ctx, 'password'), safe=""),
           )
           check_status_code(resp, 200)
   ```

   - `ensure_fixed_separation(SEPARATION_S)` makes the step last at least
     `SEPARATION_S` seconds, like a user pausing between clicks.
   - `ctx.transaction(...)` names the step, so its response time shows
     under that name in mite's stats.
   - `ctx.http.post(...)` sends the request, with the recorded headers.
   - `check_status_code(resp, 200)` fails the journey if the status isn't
     the one recorded at the end of the redirect.

4. **`scenario()`** at the bottom, which `mite scenario` uses to run the
   journey with the load settings.

**Where did the password go?** The recording has
`email=jane@example.com&password=s3cret-pass`. Field names such as
`password`, `token`, `Authorization` and `email` look like credentials, so
the converter took their values out of the file and reads them from
mite's config when the journey runs: `_config(ctx, 'password')`. The
header lists the keys to set:

```python
#   export MITE_CONF_email=...
#   export MITE_CONF_password=...
```

This keeps passwords out of files you share. It only catches fields with
names like these, so always read the file before you commit it.

**Why is every step `Page 1`?** The transaction names group steps by the
page the browser was on. Playwright counts one page per browser tab, so
the whole recording is one page. A HAR saved from Chrome DevTools starts a
new page number at each navigation.

### A4. Run it once

**Why:** check the journey works before you put load on anything.
`mite journey` runs one journey; `--runs=1` stops after one pass.
`--add-to-config=KEY:VALUE` supplies the config values from A3:

```console
mite journey shop_journey:journey_c0 --runs=1 \
  --add-to-config=email:jane@example.com --add-to-config=password:s3cret-pass
```

`shop_journey:journey_c0` means "the `journey_c0` function in
`shop_journey.py`"; run it from the folder that holds the file.

**What you see:** mite prints its stats every two seconds. Look for:

```text
Total> #Reqs:6 #Errs:0
```

6 requests (5 steps, one of which followed the redirect) and no errors.
The shop's terminal shows the same six requests as in A1. `/basket` and
`/api/basket` worked, so the journey kept the session cookie the shop set
at sign-in, as the browser did.

### A5. See it fail

**Why:** so you recognise a failure when it happens. Use a wrong password;
the shop answers `403 Forbidden` where the journey expects `200`:

```console
mite journey shop_journey:journey_c0 --runs=1 \
  --add-to-config=email:jane@example.com --add-to-config=password:wrong
```

**What you see:**

```text
Total> #Reqs:... #Errs:1
Error count 1 is over the limit of 0
mite: the test exceeded its benchmark limits
```

and the command exits with a non-zero code, so a CI job would fail. The
journey stops at the failing step, so the shop's terminal shows
`POST /login -> 403` and no basket requests after it. Leaving out the
config values fails the same way, at the first step that needs them.

The mite output counts the error but doesn't say which step failed or
why. Here the shop's terminal is the quickest way to see it.

### A6. Run it under load

**Why:** this is the point of the exercise: many copies of the journey at
once, for a set time.

Make a copy of the journey with a 10-second test and 3 copies, and set
the config as environment variables this time, named as the header says:

```console
sed -e 's/^DURATION_S = 300/DURATION_S = 10/' -e 's/^JOURNEYS = 1/JOURNEYS = 3/' \
    shop_journey.py > shop_load.py
export MITE_CONF_email=jane@example.com MITE_CONF_password=s3cret-pass
mite scenario shop_load:scenario
```

`mite scenario` runs what `scenario()` describes: `JOURNEYS` copies of the
journey, each one starting again as soon as it finishes, until
`DURATION_S` is over.

**What you see:** about 50 requests and `#Errs:0`. Where that comes from:

- one pass of the journey is 5 steps of at least 1 second
  (`SEPARATION_S`), so about 5 seconds, and makes 6 requests;
- in 10 seconds each copy finishes 2 passes and starts a third, which
  mite lets finish, so about 3 passes or 18 requests;
- 3 copies make about 50.

So the load is roughly `JOURNEYS × requests per pass ÷ seconds per pass`.
For more load, raise `JOURNEYS` or lower `SEPARATION_S`.

### A7. Several HARs at once

**Why:** a load test usually mixes several kinds of user, for example
some browsing and some buying. Give the converter several HARs, one per
kind, and it writes one journey per HAR into the same file: `journey_c0`,
`journey_c1` and so on, all started by the same `scenario()`.

```console
$ cp shop.har shop2.har
$ mite convert --allow-host=127.0.0.1:8000 shop.har shop2.har two_journeys.py
Wrote 10 requests in 2 journeys to two_journeys.py.
```

Here both HARs are the same recording, so the two journeys are the same.
With Playwright you get several HARs from one script by using several
browser contexts, each with its own `record_har_path`; each context is a
separate user with its own cookies.

## Part B: codegen script to `mite_playwright`

A `mite_playwright` journey drives a real headless browser, so it measures
what users see, including the JavaScript that fills the basket. It costs
far more per journey than `mite_http`.

### B1. Convert

```console
$ mite convert codegen.py browser_journey.py
Wrote a journey with 2 steps to browser_journey.py.
Check it for credentials before you share or commit it.
```

The converter reads the script; it doesn't run it. Compare
`browser_journey.py` with `codegen.py`:

```python
@mite_playwright
async def journey(ctx, playwright):
    browser = await playwright.chromium.launch()
    context = await browser.new_context()
    page = await context.new_page()
    try:
        async with ensure_fixed_separation(SEPARATION_S):
            async with ctx.transaction('Step 1 | 127.0.0.1:8000/'):
                await page.goto('http://127.0.0.1:8000/')
                await page.get_by_role('link', name='Sign in').click()
                ...
                await expect(page.locator('#items')).to_have_text('2 items')
        async with ensure_fixed_separation(SEPARATION_S):
            async with ctx.transaction('Step 2 | 127.0.0.1:8000/'):
                await page.goto('http://127.0.0.1:8000/')
                await expect(page).to_have_title(re.compile('Shop'))
    finally:
        await context.close()
        await browser.close()
```

- `run()` became `journey`, and `main()` and `asyncio.run()` are gone:
  `@mite_playwright` starts Playwright.
- Each `goto()` starts a transaction.
- `headless=False` is gone, so the browser runs headless. The header says
  so.
- The `close()` calls moved into `finally`, so a failing journey doesn't
  leave a browser running.
- `expect` comes from `mite_playwright`. Playwright's own `expect` rejects
  the wrapped page that collects the metrics.
- The password is still in the file as recorded:
  `fill('s3cret-pass')`. The converter doesn't move typed values to
  config. Do it by hand before sharing the file:

  ```python
  await page.get_by_label('Password').fill(ctx.config.get('password'))
  ```

### B2. Run it

```console
mite journey browser_journey:journey --runs=1
```

You get `#Errs:0`, and the shop's terminal shows the browser's requests,
including `/api/basket`, fetched by the page's JavaScript. The request
stats count only the two `goto()` page loads: clicks that load a page
are timed in their step's transaction but don't add page-load metrics.

To run it under load, edit `JOURNEYS` and `DURATION_S` and use
`mite scenario browser_journey:scenario`. Each copy runs its own browser,
so start low and watch memory and CPU.

## Part C: things the converter refuses

Each of these writes nothing and exits non-zero:

```console
$ mite convert --to=http codegen.py x.py
mite: a script converts to playwright only; to get http requests, record a HAR with it (see docs/convert.md) and convert the HAR

$ mite convert --to=browser codegen.py x.py
mite: --to=browser is not available yet; use --to=playwright, or record a HAR with the script and convert that to http

$ mite convert codegen.py browser_journey.py
mite: browser_journey.py already exists; refusing to overwrite

$ sed 's/async_api/sync_api/' codegen.py > sync.py && mite convert sync.py x.py
mite: sync.py uses the sync Playwright API; record it again with playwright codegen --target python-async
```

## Part D: run the automated tests

From the mite checkout. If `$MITE` isn't set in this terminal, run the
`export MITE=...` step from step 0 first:

```console
cd "$MITE"
hatch run test:test test/convert test/test_mite_http_checks.py
```

These need no browser. The real-browser tests carry the `playwright`
marker and are skipped there, because the test environment has no
Playwright. Run them from the tutorial venv:

```console
VIRTUAL_ENV=~/convert-tutorial/.venv uv pip install pytest pytest-asyncio pytest-httpserver
~/convert-tutorial/.venv/bin/python -m pytest -o addopts="" \
    test/convert/test_playwright.py test/test_mite_playwright.py
```

All of them should pass. The real-browser ones check that a converted
script runs in Chromium, that the `mite_playwright` wrapper handles
locator chains, popups, downloads and `expect`, and that page loads no
longer pause for half a second.

## Clean up

Stop the demo shop with Ctrl-C, then delete the scratch folder. The HARs
hold the password in the clear:

```console
rm -rf ~/convert-tutorial
```

## Known limits

- The converter redacts by field name only (`password`, `token`,
  `Authorization`, `email` and similar). A secret in an ordinarily named
  field stays in the file.
- Recorded cookies are not replayed. Record from a fresh browser session so
  the journey gets its own cookies.
- Hosts along a redirect chain are not checked.
- A failed status check shows only as an error count in the `mite journey`
  log, not which request failed.
- A HAR recorded by Playwright puts every navigation in a tab under
  `Page 1`.
- `--to=browser` (codegen to `mite_browser`) is parked.
