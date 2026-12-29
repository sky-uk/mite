# Convert a recording to a journey

`mite convert` turns a recording of a user session into a mite journey. You
record the session, convert it, set the credentials, and run the result.

```console
mite convert --allow-host=api.shop.example session.har journey.py
```

The command writes a [`mite_http`](plugins/http) journey and a scenario to
`journey.py`. It takes the input type from the extension of each source.
Give several HAR files to get one journey per file in the same output:

```console
mite convert --allow-host=api.shop.example user1.har user2.har journey.py
```

The output is a starting point, not a finished test. The converter handles
the common cases; review and edit what it writes.

## Which route fits

```text
.har ──────────────────────────────────────► mite_http       (available)
.py (Playwright) ─► run it to record a HAR ─► mite_http       (available)
.py (Playwright codegen) ─────────────────► mite_playwright (available)
.py (Playwright codegen) ─────────────────► mite_browser    (parked)
```

| You have | You want | Route |
|---|---|---|
| A HAR file from browser developer tools | `mite_http` requests | `mite convert --allow-host=HOSTS FILE.har DEST` |
| A Playwright script (`.py`) | `mite_http` requests | Record a HAR with it (see [1b](#1b-record-a-har)), then convert the HAR. |
| A Playwright codegen script (`.py`) | A real browser per journey (`mite_playwright`) | `mite convert codegen.py DEST` (see [Convert a codegen script](#convert-a-codegen-script)) |

## Install

`mite convert` comes with a plain `pip install mite` and needs no extra.
Running a journey converted from a HAR needs `mite[http]`. Recording with
Playwright, and running a journey converted from a codegen script, need
`mite[playwright]` and `playwright install chromium`.

## 1. Record

Each route starts from its own recording:

| Step | You get | Route |
|---|---|---|
| 1a | A Playwright script of your clicks | `mite_playwright`, or to record a HAR from |
| 1b | A HAR: the HTTP requests the browser sent | `mite_http` |

A HAR file holds everything the browser sent, including tokens, passwords
and email addresses. Keep it private and don't commit it. The same goes
for a script with a typed-in password.

### Which way to record

There are three ways to get a HAR. All of them convert the same way.

| Way | Steps | Pros | Cons |
|---|---|---|---|
| Chrome DevTools (1b) | Use the site, then save the HAR | No Playwright needed. Numbers the pages, so transactions get `Page N` prefixes | Manual each time. No script, so no `mite_playwright` route |
| Script, then HAR (1a, then 1b) | Record a script, then run it with `record_har_path` | Repeatable: re-run the script to record again after the site changes. The HAR matches the script exactly. Several contexts give several HARs | Two steps. Needs a small edit to the script |
| Codegen with `--save-har` (1a and 1b at once) | One codegen session | Quickest: one session gives the script and the HAR | No page grouping. The HAR records your session, not the script; see [the catches](#recording-both-at-once-with---save-har) |

For a one-off test, DevTools or `--save-har` is enough. To re-record
often, or to keep the script and the HAR in step, record the script and
run it.

### 1a. Record a Playwright script

Record the journey with Playwright's code generator, using the async
Python target. Click through the journey in the window that opens, then
close it; codegen writes the script when you do:

```console
playwright codegen --target python-async -o codegen.py https://www.shop.example/
```

To convert the script, see [Convert a codegen script](#convert-a-codegen-script).

### 1b. Record a HAR

From a browser:

1. Open Chrome DevTools (F12) and select the **Network** tab.
2. Select **Preserve log**. Set the filter to **All**, not Fetch/XHR, so
   page loads are recorded too.
3. Click through the journey you want to test.
4. Right-click the request list and choose **Save all as HAR (sanitized)**.

From a Playwright script, such as the one from 1a: add `record_har_path`
to each `new_context` call and run the script once. Playwright writes the
HAR when the context closes:

```python
context = await browser.new_context(record_har_path="journey.har")
...
await context.close()
```

If the script fails before `close()`, the HAR is missing or empty; fix the
error and run it again.

Keep the `.har` extension, not `.zip`, and don't set
`record_har_content="attach"`: the converter reads the request bodies from
the HAR itself. A script with several contexts writes one HAR per context;
pass them all to `mite convert` to get one journey each.

Playwright groups all navigations in one tab under a single page, so the
transactions of such a journey share one `Page 1` prefix. A HAR from
DevTools starts a new page at each navigation.

### Recording both at once with `--save-har`

Codegen can also save a HAR of the session it records, so one command
does 1a and 1b:

```console
playwright codegen --target python-async \
  -o codegen.py --save-har=journey.har https://www.shop.example/
```

It converts and runs like any other HAR, with these catches:

- **No page grouping.** `--save-har` records in Playwright's "minimal"
  mode, which leaves out the HAR's page information. Transactions are
  named `GET www.shop.example/login` instead of
  `Page 1 | GET www.shop.example/login`. Request bodies, config values,
  redirects and status checks are the same as in a full HAR.
- **The HAR is of your clicks, not of the script.** Wrong clicks and extra
  pages from the session are in the HAR, and editing the script later
  doesn't change the HAR. Record again, or record the HAR from the edited
  script as in 1b.
- **Close the window normally.** The HAR is written when codegen ends.
  After stopping codegen any other way, check the HAR isn't missing or
  empty.
- **One HAR per session.** For several users, each with their own HAR,
  use a script with one context per user, each with its own
  `record_har_path`.
- `--save-har-glob=PATTERN` keeps only matching URLs. `--allow-host` does
  the same at conversion time and lists what it leaves out, so you don't
  need both.

### Tips

- **Start from a fresh session.** Recorded cookies are not replayed, so a
  journey that relies on a cookie set before the recording fails. A new
  DevTools incognito window, or a new Playwright context, starts clean.
- **Record only the journey.** Every page you open while recording ends up
  in the HAR. Have the start page open, start recording, do the journey,
  stop.
- **Check the HAR isn't empty** before converting: `ls -l journey.har`.
  An empty or missing HAR usually means the script failed before
  `context.close()`, or codegen was stopped without closing its window.
- **Run the script on its own first.** If `python codegen.py` doesn't get
  through the journey, recording a HAR from it won't either.
- **Hide the browser when recording from a script.** `launch(headless=True)`
  gives the same HAR without a window.

For a guided walk-through against a demo site, see
`examples/convert-tutorial/README.md` in the mite repository.

## 2. Convert

`--allow-host` is required. Run the command without it first: it writes
nothing and lists the hosts in the recording, with request counts:

```console
$ mite convert session.har journey.py
mite: no --allow-host given; nothing was written

Hosts in session.har (request counts, 61 static assets not counted):
     27  api.shop.example
      3  www.shop.example
     13  cdn.consent-vendor.example
      ...

Choose the hosts you want to test, for example: mite convert --allow-host=api.shop.example session.har journey.py
```

Then convert again, keeping only the hosts you own and want to test. Give
several hosts as one comma-separated list. `*` matches any part of a name:

```console
mite convert --allow-host=api.shop.example,www.shop.example session.har journey.py
mite convert --allow-host='*.shop.example' session.har journey.py
```

Quote a glob. Without quotes your shell expands the `*` itself, and zsh
refuses to run the command when nothing matches. Plain host names need no
quotes.

The converter drops requests to all other hosts, such as analytics, consent
banners and chat widgets, and names them in the header of the file. It also
drops static assets and CORS preflights. Static assets are images, CSS,
JavaScript and fonts. Add `--include-static` to keep them.

| Option | What it does |
|---|---|
| `--allow-host=HOSTS` | Required. The hosts to keep, comma separated; globs such as `*.shop.example` and `host:8000` work. |
| `--include-static` | Keep static assets and CORS preflights on the kept hosts. |
| `--to=http` | The only target for a `.har`, and the default. `--to=playwright` and `--to=browser` are errors for a HAR, because it has no page. |

`DEST` must not exist, because the command never overwrites a file. The
file can hold host names and request shapes from a private system; keep it
private.

### Redirects

A redirect is replayed as one request that follows it. The later hops of the
chain are not repeated, and the request expects the status of the last hop.
If the recording doesn't show where a redirect leads, the request accepts any
2xx or 3xx status.

The converter does not check the hosts along a redirect chain. If a redirect
leads to a host you don't want to load, edit that request: add
`allow_redirects=False` and expect the 3xx status.

## 3. Set credentials

The converter replaces the values of headers, query parameters and body
fields whose names look like credentials: for example `Authorization`,
`token`, `session`, `password`, `csrf` and `email`. Each value becomes a
config key, and the top of the generated file lists them:

```python
# Values that looked like credentials were removed. Set them before
# running:
#   export MITE_CONF_email=...
#   export MITE_CONF_x_api_token=...
```

Set them as environment variables, or supply them in any other way that mite
config allows (see {doc}`config`). A journey that runs without a key it needs
stops with `Missing config 'x_api_token': set MITE_CONF_x_api_token`.

The application issues some tokens during the journey, for example at login.
Set these as config too. The converter does not capture them.

The journey starts with no cookies and keeps the ones the server sets while
it runs. Recorded cookies are not replayed, so record from a fresh browser
session: a journey that relies on a cookie from before the recording fails.

## 4. Run

From the directory that holds `journey.py`, run the journey once to check
that it works:

```console
mite journey journey:journey_c0 --runs=1
```

A request that gets a different status code from the recording fails the
journey with an `UnexpectedResponseCodeError`, which names the URL. A
recorded `304 Not Modified` accepts either 200 or 304.

To run it under load, edit the settings at the top of the file:

```python
SEPARATION_S = 1  # minimum seconds each request takes
DURATION_S = 300
# Copies of each journey running at once; each copy repeats its
# requests until DURATION_S ends.
JOURNEYS = 1
```

Then run the scenario:

```console
mite scenario journey:scenario
```

- `SEPARATION_S` is the minimum time each request lasts, measured from the
  start of the request, as in {doc}`pacing`. The recorded timing is not
  used.
- `JOURNEYS` is how many copies of each journey run at once. Each copy
  repeats its requests until `DURATION_S` ends, so the request rate is
  about `JOURNEYS` divided by `SEPARATION_S`, or lower when the server is
  slower than the separation. Edit the `scenario()` function for a
  different number per journey or other load shapes; see
  {doc}`volume-model`.

## What the generated file looks like

The mite repository has an example recording, `test/har/sample.har`, and its
converted output, `test/convert/sample_journey.py`. A request looks like
this:

```python
    async with ensure_fixed_separation(SEPARATION_S):
        async with ctx.transaction('Page 1 | POST api.shop.example/api/login'):
            resp = await ctx.http.post(
                'https://api.shop.example/api/login',
                headers={
                    'content-type': 'application/json',
                },
                data='{"email":"' + json.dumps(_config(ctx, 'email'))[1:-1] + '","password":"' + json.dumps(_config(ctx, 'password'))[1:-1] + '"}',
            )
            check_status_code(resp, 200)
```

The journey escapes each config value with `json.dumps`, so a value that
contains a quote or a backslash still gives valid JSON.

- A comment above the first request of each page names that page.
- Transaction names leave out the query string, so repeated calls
  aggregate in dashboards.
- The journey sends each request body as recorded, with config values in
  place of the removed values.
- The journey sends the recorded request headers except `Cookie`,
  `Content-Length` and `Accept-Encoding`. The cookie jar supplies cookies,
  the client computes the length, and the client offers only the
  compressions it can decode: browsers also offer `br`, which it can't.

## Convert a codegen script

Record the script as in [1a](#1a-record-a-playwright-script), then convert
it:

```console
mite convert codegen.py journey.py
```

The converter reads the script and rewrites it; it never runs it.

- `run()` becomes a `@mite_playwright` journey named `journey`. The
  decorator starts Playwright, so `main()`, `asyncio.run()` and
  `async with async_playwright()` are dropped.
- Each `goto()` starts a new transaction, named after the URL without its
  query string, such as `Step 2 | www.shop.example/basket`. Each step lasts
  at least `SEPARATION_S` seconds.
- The browser always runs headless, and `page.pause()` is removed. The
  header of the file says when either happened.
- The `close()` calls move into a `finally`, so a failing journey doesn't
  leave a browser running.
- `expect` is imported from `mite_playwright`, which accepts the wrapped
  page and locators (see {doc}`plugins/playwright`).

The settings at the top are the same as for a HAR: `SEPARATION_S`,
`DURATION_S` and `JOURNEYS`. Each copy of the journey runs its own browser,
so start with few copies and watch the runner's memory and CPU.

Values typed into fields, such as passwords in `fill()` calls, stay in the
file as recorded. Replace them with config before you share the file, for
example `await page.get_by_label("Password").fill(ctx.config.get("password"))`
with `MITE_CONF_password` set.

The converter takes `--target python-async` output only. It rejects sync
scripts, pytest tests and scripts in other languages with a message that
says why. `--to=http` is not a route for a script: record a HAR with it
instead (see [1b](#1b-record-a-har)).
`--to=browser` is parked and returns an error.

Run the journey with `mite journey journey:journey --runs=1`. Every runner
needs the browser: `pip install 'mite[playwright]'` and
`playwright install chromium`.

## Responsibility and secrets

The converter removes credentials by known field names only, such as
`password`, `token` and `Authorization`. A secret in a field with an
ordinary name, in a multipart body, in a URL path, or shorter than four
characters stays in the output.

The generated file is a starting point. Review it and edit it, even if an AI
assistant helps you. Check it for credentials and personal data before you
share it or commit it. You are responsible for what you record, what you
keep, and who you share it with. The recording holds the secrets in the clear,
so delete it when you finish.
