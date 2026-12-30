# Tutorial: turn a recording into a mite load test

This tutorial walks through `mite convert` from start to finish against a
small demo shop that runs on your machine. It has four parts:

1. [Set up](#set-up): a Python environment and the demo shop.
2. [Record the journey](#record-the-journey): one Playwright session gives
   you a script and a HAR.
3. [Convert the recording](#convert-the-recording): the HAR to a
   `mite_http` journey and the script to a `mite_playwright` journey, then
   run them.
4. [Run the tests](#run-the-tests): the converter's automated tests, with
   hatch.

It takes about 30 minutes.

## Set up

### What you need

- macOS or Linux, Python 3.11+, [`uv`](https://docs.astral.sh/uv/)
- A checkout of `mite`
- [Hatch](https://hatch.pypa.io/), for the last part only

### Where you work

You work in this folder, `examples/convert-tutorial/` in your mite
checkout. Everything the tutorial creates stays here, and this folder's
`.gitignore` keeps it out of git: the environment, recordings and
generated journeys. [Clean up](#clean-up) shows how to see and remove it
all.

Every terminal you use for this tutorial must be in this folder with the
environment active. That includes the one for the demo shop.

### Create the environment

Run these lines one at a time, and stop at the first one that prints an
error. Go to this folder, then create and activate the environment:

```console
cd path/to/mite/examples/convert-tutorial   # wherever your checkout is
uv venv -p 3.12 .venv
source .venv/bin/activate
```

Install mite from this checkout (`../..` is its top folder) with
Playwright, then the browser that Playwright drives:

```console
uv pip install -e "../..[http,playwright]"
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

The first `mite` command may print a few `SyntaxWarning` lines from the
`docopt` package. They are harmless; ignore them.

### If `ready` doesn't print

| Error | Cause | Fix |
|---|---|---|
| `uv pip install` says the path doesn't exist | You aren't in `examples/convert-tutorial` | `cd` there and run the install lines again |
| `No module named 'playwright'` or `'mite_http'` | The install didn't run, or ran into another environment | `source .venv/bin/activate`, then the install lines again |

### Start the demo shop

[`demo_site.py`](demo_site.py) is a small shop with a home page, a
sign-in form that redirects to the basket and sets a session cookie, and a
basket page that loads its items from a JSON API with JavaScript. The
password is `s3cret-pass`.

Start it in a second terminal and leave it running. It prints every
request it gets, which is handy for seeing what a journey does:

```console
cd path/to/mite/examples/convert-tutorial
source .venv/bin/activate
python demo_site.py
```

Open <http://127.0.0.1:8000/> and sign in with any email and the password
`s3cret-pass` to see the journey you are about to record.

## Record the journey

### Two files from one session

Playwright's **code generator** (codegen) opens a browser, watches what
you do, and writes it down as a Python script. With `--save-har` it also
saves a **HAR** ("HTTP Archive"): a JSON file of every HTTP request the
browser sent and the response it got.

One session gives the two files the rest of the tutorial converts:

| File | What it is | Converts to |
|---|---|---|
| `shop_codegen.py` | A Playwright script of your clicks | `mite_playwright`: a real browser per journey |
| `shop.har` | The HTTP requests the browser sent | `mite_http`: the requests only, no browser |

### Record

With the demo shop running, run:

```console
python -m playwright codegen --target python-async \
  -o shop_codegen.py --save-har=shop.har http://127.0.0.1:8000/
```

- `--target python-async` writes the async Python form of the script, the
  only form the converter reads.
- `-o shop_codegen.py` is where the script goes.
- `--save-har=shop.har` is where the HAR goes.

A browser window and a Playwright Inspector window open. In the browser:

1. Click **Sign in**.
2. Fill in **Email** with any address, for example `jane@example.com`.
3. Fill in **Password** with `s3cret-pass`.
4. Click **Log in**. The basket opens and, after a moment, shows
   "2 items".
5. Optional: in the browser's codegen toolbar, choose the **Assert text**
   tool and click "2 items". This records a check that the basket
   loaded.
6. Close the browser window.

Do only these steps: anything else you click is recorded too.

### Check what you got

Codegen writes both files when you close the window:

```console
ls -l shop_codegen.py shop.har
```

`shop.har` is about 10 KB. If it is missing or empty, codegen was stopped
some other way, for example with Ctrl-C. Record again, and close the
window to finish.

The shop's terminal shows the requests your browser made:

```text
GET / -> 200
GET /login -> 200
POST /login -> 302
GET /basket -> 200
GET /api/basket -> 200
```

### Read the script

Open `shop_codegen.py`. It should look like [`codegen.py`](codegen.py) in
this folder, a recording of the same steps. The part that matters is
`run()`:

```python
async def run(playwright: Playwright) -> None:
    browser = await playwright.chromium.launch(headless=False)
    context = await browser.new_context()
    page = await context.new_page()
    await page.goto("http://127.0.0.1:8000/")
    await page.get_by_role("link", name="Sign in").click()
    await page.get_by_label("Email").click()
    await page.get_by_label("Email").fill("jane@example.com")
    await page.get_by_label("Password").fill("s3cret-pass")
    await page.get_by_role("button", name="Log in").click()
    await expect(page.locator("#items")).to_have_text("2 items")

    # ---------------------
    await context.close()
    await browser.close()
```

- `launch()` starts a browser. `headless=False` shows its window.
- `new_context()` makes a **browser context**: a fresh, private browser
  session with its own cookies, like an incognito window. Options for the
  whole session go here; recording a HAR is one of them.
- `new_page()` opens a tab, and `goto()` loads a URL in it.
- `get_by_role(...)`, `get_by_label(...)` and `locator(...)` find an
  element the way a user would, by its role, label or text, and
  `click()` or `fill()` acts on it.
- `expect(...)` checks the page, here that the basket shows 2 items, so
  the script fails if the page is wrong. It is there only if you did step
  5 above.
- `close()` ends the session and the browser.

The code after `run()` only starts Playwright and calls `run()`.

Run the script to check it replays your clicks:

```console
python shop_codegen.py
```

A browser opens, signs in and closes again.

### Read the HAR

Open `shop.har` in an editor. Under `log.entries` there is one entry per
request, each with its `request` and `response`. Find the `POST` to
`/login`: its `postData` holds the email and password you typed, in the
clear. That's why a HAR must never be shared or committed.

### Other ways to record

This tutorial records the script and the HAR in one session because it's
the quickest way. The HAR codegen saves leaves out page information, so
the journeys' steps are named after their URL only (you'll see this
below). You can also save a HAR from Chrome DevTools, or record one by
running a script with the `record_har_path` option. For each way, its
pros and cons, and tips, see [Record](../../docs/convert.md#1-record) in
`docs/convert.md`.

## Convert the recording

### To `mite_http`

#### How it works

`mite convert` reads the HAR and writes a Python file with a **`mite_http`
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

#### List the hosts

A real page talks to many hosts: the site itself, but also analytics,
ads, fonts and chat widgets. You must not send load to hosts you don't
own, so the converter makes you name the hosts to keep, with
`--allow-host`. Without the option, it writes nothing and lists the hosts
in the recording, so you can choose:

```console
$ mite convert shop.har shop_journey.py
mite: no --allow-host given; nothing was written

Hosts in shop.har (request counts, 0 static assets not counted):
      5  127.0.0.1:8000

Choose the hosts you want to test, for example: mite convert --allow-host=127.0.0.1:8000 shop.har shop_journey.py
```

The demo shop is the only host, with 5 requests. On a real site you would
see a longer list and keep only your own hosts, for example
`--allow-host='*.myshop.com'`. "Static assets" are images, CSS, scripts
and fonts; the converter leaves them out by default because they usually
come from a CDN, not from the system you are testing.

#### Convert

```console
$ mite convert --allow-host=127.0.0.1:8000 shop.har shop_journey.py
Wrote 4 requests in 1 journey to shop_journey.py.
Check it for credentials before you share or commit it.
```

Four requests, not five, because two of the recorded requests are one
step for the user:

| # | Recorded request | In the journey |
|---|---|---|
| 1 | `GET /` | Step 1 |
| 2 | `GET /login` | Step 2 |
| 3 | `POST /login`, answered `302` "go to `/basket`" | Step 3, which follows the redirect and expects `200` |
| 4 | `GET /basket` | Part of step 3: the redirect it followed |
| 5 | `GET /api/basket` (sent by the page's JavaScript) | Step 4 |

A 302 is the server saying "go to this other page". The browser followed
it automatically, so the HAR shows two requests. The journey sends
`POST /login` and lets mite's HTTP client follow the redirect the same
way, so `/basket` is still requested at replay; it just isn't a step of
its own. That's why the run below shows 5 requests for 4 steps.

#### Read the journey

Open `shop_journey.py`. From top to bottom:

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
       async with ctx.transaction('POST 127.0.0.1:8000/login'):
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

#### Where the password went

The recording has `email=jane%40example.com&password=s3cret-pass`. Field
names such as `password`, `token`, `Authorization` and `email` look like
credentials, so the converter took their values out of the file and reads
them from mite's config when the journey runs: `_config(ctx, 'password')`.
The header lists the keys to set:

```python
#   export MITE_CONF_email=...
#   export MITE_CONF_password=...
```

This keeps passwords out of files you share. It only catches fields with
names like these, so always read the file before you commit it.

#### Step names

Each step is named after its method and URL, such as
`POST 127.0.0.1:8000/login`, under one comment, "Requests not linked to a
page". A HAR saved from Chrome DevTools has page information, and there
the names start with the page, such as `Page 2 | POST ...`.

#### Run it once

Check the journey works before you put load on anything. `mite journey`
runs one journey; `--runs=1` stops after one pass.
`--add-to-config=KEY:VALUE` supplies the config values:

```console
mite journey shop_journey:journey_c0 --runs=1 \
  --add-to-config=email:jane@example.com --add-to-config=password:s3cret-pass
```

`shop_journey:journey_c0` means "the `journey_c0` function in
`shop_journey.py`"; run it from the folder that holds the file.

mite prints its stats every two seconds. Look for:

```text
Total> #Reqs:5 #Errs:0
```

5 requests (4 steps, one of which followed the redirect) and no errors.
The shop's terminal shows the same requests as your recording. `/basket`
and `/api/basket` worked, so the journey kept the session cookie the shop
set at sign-in, as the browser did.

#### See it fail

Know what a failure looks like before you need to. Use a wrong password;
the shop answers `403 Forbidden` where the journey expects `200`:

```console
mite journey shop_journey:journey_c0 --runs=1 \
  --add-to-config=email:jane@example.com --add-to-config=password:wrong
```

The run ends with:

```text
Error count 1 is over the limit of 0
mite: the test exceeded its benchmark limits
```

and the command exits with a non-zero code, so a CI job would fail. The
journey stops at the failing step, so the shop's terminal shows
`POST /login -> 403` and no basket requests after it. Leaving out the
config values fails the same way, at the first step that needs them.

The mite output counts the error but doesn't say which step failed or
why. Here the shop's terminal is the quickest way to see it.

#### Run it under load

This is the point of the exercise: many copies of the journey at once,
for a set time. The load settings are at the top of the generated file.
Copy `shop_journey.py` to `shop_load.py`, and in the copy change:

1. `DURATION_S = 300` to `DURATION_S = 10`, for a 10-second test instead
   of 5 minutes;
2. `JOURNEYS = 1` to `JOURNEYS = 3`, to run 3 copies of the journey at
   once.

This time, set the config as environment variables instead of
`--add-to-config`. The names are the ones the file's header lists:

```console
export MITE_CONF_email=jane@example.com MITE_CONF_password=s3cret-pass
mite scenario shop_load:scenario
```

`mite scenario` runs what `scenario()` describes: `JOURNEYS` copies of the
journey, each one starting again as soon as it finishes, until
`DURATION_S` is over.

You get about 45 requests and `#Errs:0`. Where that comes from:

- one pass of the journey is 4 steps of at least 1 second
  (`SEPARATION_S`), so about 4 seconds, and makes 5 requests;
- in 10 seconds each copy finishes 2 passes and starts a third, which
  mite lets finish, so 3 passes or 15 requests;
- 3 copies make 45.

So the load is roughly `JOURNEYS × requests per pass ÷ seconds per pass`.
For more load, raise `JOURNEYS` or lower `SEPARATION_S`.

#### Several HARs at once

A load test usually mixes several kinds of user, for example some
browsing and some buying. Give the converter several HARs, one per kind,
and it writes one journey per HAR into the same file: `journey_c0`,
`journey_c1` and so on, all started by the same `scenario()`. Copy
`shop.har` to `shop2.har`, then:

```console
$ mite convert --allow-host=127.0.0.1:8000 shop.har shop2.har two_journeys.py
Wrote 8 requests in 2 journeys to two_journeys.py.
```

Here both HARs are the same recording, so the two journeys are the same.
For real, record one HAR per kind of user.

### To `mite_playwright`

#### How it works

A `mite_playwright` journey drives a real headless browser, so it measures
what users see, including the JavaScript that fills the basket. It costs
far more per journey than `mite_http`: every running copy is a whole
browser.

The converter reads the script and rewrites it as a journey; it never
runs it.

#### Convert

```console
$ mite convert shop_codegen.py browser_journey.py
Wrote a journey with 1 step to browser_journey.py.
Check it for credentials before you share or commit it.
```

#### Read the journey

Open `browser_journey.py` and compare it with `shop_codegen.py`:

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
    finally:
        await context.close()
        await browser.close()
```

- `run()` became `journey`, and `main()` and `asyncio.run()` are gone:
  `@mite_playwright` starts Playwright.
- Each `goto()` starts a new step, timed as one transaction. Your
  recording has one `goto()`, so the whole sign-in is one step; clicks that
  load a page don't start a new one. A script that visits several pages
  with `goto()` gets one step per page.
- `headless=False` is gone, so the browser runs headless. The header says
  so.
- The `close()` calls moved into `finally`, so a failing journey doesn't
  leave a browser running.
- `expect` comes from `mite_playwright`. Playwright's own `expect` rejects
  the wrapped page that collects the metrics.

#### Move the password to config

The password is still in the file as recorded: `fill('s3cret-pass')`.
Unlike the HAR converter, this converter doesn't move typed values to
config. Change that line in `browser_journey.py` to read the password
from config:

```python
await page.get_by_label('Password').fill(ctx.config.get('password'))
```

#### Run it

```console
mite journey browser_journey:journey --runs=1 --add-to-config=password:s3cret-pass
```

You get `Total> #Reqs:1 #Errs:0`, and the shop's terminal shows the
browser's requests, including `/api/basket`, fetched by the page's
JavaScript. The request count includes only the `goto()` page load:
clicks that load a page are timed in their step's transaction but don't
add page-load metrics.

To run it under load, edit `JOURNEYS` and `DURATION_S` and use
`mite scenario browser_journey:scenario`. Each copy runs its own browser,
so start low and watch memory and CPU.

### When the converter refuses

Each of these writes nothing and exits non-zero.

A script converts to `mite_playwright` only, and `mite_browser` isn't
available yet:

```console
$ mite convert --to=http shop_codegen.py x.py
mite: a script converts to playwright only; to get http requests, record a HAR with it (see docs/convert.md) and convert the HAR

$ mite convert --to=browser shop_codegen.py x.py
mite: --to=browser is not available yet; use --to=playwright, or record a HAR with the script and convert that to http
```

It never overwrites a file:

```console
$ mite convert shop_codegen.py browser_journey.py
mite: browser_journey.py already exists; refusing to overwrite
```

Codegen can also write scripts for Playwright's synchronous API, which the
converter doesn't read. To see what happens, copy `shop_codegen.py` to
`sync.py` and, in the copy, change `playwright.async_api` on the import
line to `playwright.sync_api`. Then:

```console
$ mite convert sync.py x.py
mite: sync.py uses the sync Playwright API; record it again with playwright codegen --target python-async
```

### Known limits

- The HAR converter redacts by field name only (`password`, `token`,
  `Authorization`, `email` and similar). A secret in an ordinarily named
  field stays in the file.
- The script converter keeps typed values, passwords included, as
  recorded.
- Recorded cookies are not replayed. Record from a fresh browser session
  so the journey gets its own cookies.
- Hosts along a redirect chain are not checked.
- A failed status check shows only as an error count in the `mite
  journey` log, not which request failed.
- `--to=browser` (a script to `mite_browser`) is parked.

## Run the tests

### Converter tests

The repository runs its tests with hatch. From the top of the mite
checkout:

```console
cd ../..
hatch run test:test test/convert test/test_mite_http_checks.py
```

`test/convert` covers both converters and the `mite convert` command;
`test/test_mite_http_checks.py` covers the status check the HAR journeys
use. They need no browser.

### Browser tests

The tests that need a real browser carry the `playwright` marker. The
repository's hatch test environment has no Playwright, so they are
skipped there. Run them with the tutorial's environment, which has it,
still from the top of the checkout:

```console
uv pip install pytest pytest-asyncio pytest-httpserver
python -m pytest -o addopts="" test/convert/test_playwright.py test/test_mite_playwright.py
```

They check that a converted script runs in Chromium, that the
`mite_playwright` wrapper handles locator chains, popups, downloads and
`expect`, and that page loads no longer pause for half a second.

## Clean up

Stop the demo shop with Ctrl-C. Then, from this folder, list what the
tutorial created. These are the files `.gitignore` hides from
`git status`:

```console
cd examples/convert-tutorial
git status --short --ignored .
```

The HARs hold the password in the clear, so delete them when you finish.
To delete everything the tutorial created, including `.venv`, first see
what would go with `-n`, then run it without:

```console
git clean -n -d -X .
git clean -f -d -X .
```

`-X` removes only ignored files, so the tutorial's own files stay.
