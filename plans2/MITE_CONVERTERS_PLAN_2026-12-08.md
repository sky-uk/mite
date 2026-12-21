# Mite converters plan: `mite convert`

**Status: reviewed, on hold.** The final review gave Anthropic: approved, and OpenAI: `needs-revision`. A verification pass after the edits gave `needs-revision` from both, on one point only: the golden-file handoff between Phases 2 and 3. That is now fixed below, along with two minor wording items. OpenAI said it does not consider the deliberate decision on unverifiable redirects (follow and note; see Risks) blocking. Neither reviewer has seen the last edits. Nothing starts until the `feature/cli-rework-4.0` PR merges into `mite-v4-major-release`. Then rebase, re-verify the plugin API, and run a couple of extra review cycles.

Supersedes the earlier plan in this file (which kept a `mite har` alias and has been scrapped).

## Goal

Replace `mite har` with one plugin command, `mite convert [options] SOURCE DEST`. It:
- converts a HAR to an mite_http journey, filtered by host;
- converts a Playwright Python codegen script to mite_playwright or mite_browser, statically;
- records a HAR live from a codegen script, then converts it to mite_http.

Also fix the mite_playwright wrapper, and fix mite_browser as a prerequisite for the browser target. The audience is technical users, including non-experts, and the tool does not try to protect people from their own choices.

```
.py ──► mite_playwright    (--to=playwright, default)   [Phase 4]
 │
 ├───► mite_browser        (--to=browser, niche)        [Phase 5b]
 │
 └───► run live ► HAR ───► mite_http   (--to=http)      [Phase 5]
.har ─────────────────────► mite_http   (default)       [Phase 2]
```

## Settled decisions

- **Scope:** Python codegen input only. Hard rename with no alias. Nothing is believed to use `mite har` (not verified), so there is no consumer check.
- **Command shape:** a single command, no subcommands. The input type comes from the extension (`.har` or `.py`). `DEST` is required, written mode `0600`, and never overwritten.
- **Output rules:**
  - HAR output is mite_http only. The mite_browser HAR output is removed.
  - Unsupported calls become runtime `NotImplementedError` placeholders, and `--strict` aborts.
  - One journey per browser context in one DEST file (`journey_c0`, `journey_c1`, one `scenario()` entry each), with no HAR merge.
  - `Secrets` is reused.
- **Extras:** jinja2 moves to a new `convert` extra. A new `playwright` extra has a CI TODO.
- **Live run:**
  - It executes the user's own script, AST-modified, with a diff and a consent prompt.
  - Filtering is best effort, and the docs say so. No containment ticket is opened. The proxy, resolver-rule and namespace options are rejected as out of scope.
  - Leak detection is not built.
- **mite_browser:** the bug fixes are a separate phase that lands before the `--to=browser` target. The Phase 5a form-method change is Breaking, with no deprecation warning.
- **Gate:** everything waits on the cli-rework merge. The changelog heading is `feature/converters-4.0`. No branch is created without asking.

## Options

| Option | Applies to | Purpose |
|---|---|---|
| `--to=http\|playwright\|browser` | all | Picks the target. `.py` to `http` is the live path. |
| `--strict` | static `.py` | Abort on the first unsupported call. |
| `--allow-host=HOSTS` | `.har` (required), live (optional) | One option, hosts separated by `;`, globs allowed, quoted in a shell. |
| `--yes` | live | Skips the confirmation, and is required with no TTY. |
| `--har-out=PATH` | live | Keeps the recorded HARs as `PATH.c0.har`, `PATH.c1.har`, mode `0600`, never overwritten. |
| `--include-static` | `.har` and live | Keeps static assets and CORS preflights, as the old `mite har` did. |

Not options:
- **Sleep time:** the generated file has a top-of-file `SLEEP_TIME_S = 1` that you can edit.
- **Timeout:** the modified script has a `TIMEOUT_SECONDS = 300` constant.
- **Repeat `--allow-host`:** one option with `;`-separated hosts replaces the old repeatable `--host`.

Usage text, in prose:
- **Usage:** `mite convert [options] SOURCE DEST`.
- **Options:** one line each, with the global options not repeated.
- **Examples** (each on one line, so none starts with `-`):
  - `mite convert --allow-host="example.com;*.example.com" session.har journey.py`
  - `mite convert codegen.py journey.py`
  - `mite convert --to=browser codegen.py journey.py`
  - `mite convert --to=http codegen.py journey.py`
  - `mite convert --to=http --allow-host="sso.example.com" codegen.py journey.py`

## Behaviour matrix

| Source | `--to` | Behaviour |
|---|---|---|
| `.har` | default or `http` | `--allow-host` is required. Keep only matching requests, and list the kept and dropped hosts in the DEST header. |
| `.har` | `playwright` or `browser` | Usage error, because a HAR has no page. |
| `.py` | default or `playwright` | Static AST conversion with a conversion report on stderr. Contacts no host. |
| `.py` | `browser` | Static conversion with the inlined resolver, after Phase 5a. Experimental banner if the gate says so. |
| `.py` | `http` | Live recording, then host-filtered conversion to mite_http. |
| other | any | Usage error. |

Host rules:
- **`.har` with no `--allow-host`:** write nothing, print the host report and a hint, as the old command did.
- **No request matches:** write nothing.
- **Live path:** approved hosts are the literal `page.goto` hosts plus `--allow-host`. The same set filters the recorded HAR, and unapproved-host calls are dropped from DEST and named in the header.
- **Static conversions:** contact no host, so `--allow-host` and `--include-static` are errors for them.

**Redirect rule, for both `.har` and live.** Hosts are checked on every hop of a redirect chain, not just the first request. It applies to a 3xx response other than 304 that has a `redirectURL` or `Location`. A relative destination is resolved against the request URL.

| Case | Generated request |
|---|---|
| Destination host is unlisted | The first request is kept and does **not** follow the redirect. Its expected status is the recorded 3xx, and the later hops are not emitted. |
| Chain entirely within allowed hosts, every hop present | Collapsed and followed, as before. |
| Destination can't be verified (the next hop is missing from the HAR, or there is no `redirectURL` or `Location`) | **Followed, and noted** in the header as "redirect not verified". This is an accepted risk (see Risks). |

- **After a redirect isn't followed:** the journey carries on with the later requests on allowed hosts. It stays a flat sequence, and later requests that depended on the skipped flow may fail.
- **Reporting:** the DEST header and the end-of-run report list the redirects not followed, naming the host and hinting at `--allow-host`, and list unverified redirects separately. The exit status is 0.
- **Why:** `mite_http` follows redirects by default (`allow_redirects` defaults to `True`). Without the rule, a replay would hit the unlisted host at your target rate. The old converter has the same weakness: `set_expected_status_code` removes redirect targets without checking their host.
- **Limit:** a server can change a redirect after the recording, so the rule only covers what the HAR shows. The docs say so.

## Generated file

- **Constants:** a block at the top, in the style of `DURATION_S`.
  - `SLEEP_TIME_S = 1`, where `0` selects the recorded gaps.
  - `RECORDED_GAPS_S_cN`, a list per journey, used only when `SLEEP_TIME_S` is `0`.
  - `TARGET_TPS_cN`, one per journey (default 1), with a comment saying so.
- **Computed at run time:** the journey length and request counts, from `SLEEP_TIME_S` or the gaps, not fixed at generation.
- **Per request:** `ensure_fixed_separation(SLEEP_TIME_S or RECORDED_GAPS_S_cN[i])`.
- **`scenario()`:** one entry per journey.
- **Header:** the source name, the kept and dropped hosts, the redirects not followed, the redirects not verified, and the dropped static assets.

## Error table

All messages are one-line `mite: ...`, raised as `CommandError`, except the host report, which is multi-line. Tests assert the exact text.

| Mistake | Message |
|---|---|
| HAR with playwright or browser | `mite: a HAR has no page; --to=playwright and --to=browser need a codegen .py script` |
| Unknown extension | `mite: cannot infer input type from '<name>'; expected .har or .py` |
| Unknown `--to` | `mite: --to must be http, playwright or browser, got '<x>'` |
| DEST exists | `mite: <dest> already exists; refusing to overwrite` |
| `--har-out` file exists | `mite: <path> already exists; refusing to overwrite` |
| `.har` with no `--allow-host` (multi-line) | `mite: no --allow-host given; nothing was written`, a blank line, `Hosts in <file> (request counts, N static assets not counted):`, one line per host, then `Choose the hosts you want to test, for example: mite convert --allow-host="<top host>" <file> <dest>` |
| No request matched | `mite: no requests in <file> match --allow-host="<value>"; nothing was written` |
| `--allow-host` or `--include-static` with a static conversion | `mite: --<opt> only applies to a .har source or to --to=http with a .py source` |
| `--yes` or `--har-out` outside the live path | `mite: --<opt> only applies to --to=http with a .py source` |
| `--strict` outside static conversion | `mite: --strict only applies to --to=playwright or --to=browser` |
| Dynamic `goto` | `mite: <file>:<line>: page.goto() has a non-literal URL; pass --allow-host="host1;host2"` |
| `page.pause()` or similar | `mite: <file>:<line>: <call> needs a person at the keyboard and cannot be recorded; remove it` |
| Unsupported context form | `mite: <file>:<line>: <form> is not supported for recording; supported: new_context, new_page` |
| Missing convert extra | `mite: converting a HAR needs the 'convert' extra: pip install mite[convert]` |
| Missing playwright | `mite: recording needs the 'playwright' extra: pip install mite[playwright]` |
| Missing Chromium | `mite: Chromium is not installed: run 'playwright install chromium'` |
| No TTY and no `--yes` | `mite: refusing to run the script without confirmation; pass --yes when there is no terminal` |
| Declined | `mite: cancelled; nothing was run` |
| Timeout | `mite: script did not finish within 300s; the recording is incomplete and no <dest> was written` |
| Script failed, killed, or HAR missing or unreadable | `mite: the recording is incomplete (<reason>); no <dest> was written` |
| Empty HAR | `mite: the script recorded no requests; nothing to convert` |
| `--strict` violation | `mite: <file>:<line>: unsupported codegen call: <source>` |
| Plugin cannot import | Core prints `mite: the convert command is not available on this host: <error>`. |

## Live-run safety model

The consent text says four things:
1. The script runs as arbitrary Python with your local privileges.
2. Host filtering is best effort. Some requests, such as redirects, can still reach other hosts. Calls to unlisted hosts are dropped from `DEST` by the host filter, except that a redirect whose destination can't be verified is still followed (see the redirect rule).
3. The recorded HAR contains credentials.
4. Nothing here promises containment.

Mechanisms:
- **Routes:** `context.route("**/*", handler)` filters the original requests. `service_workers="block"` is set on each context.
- **Context rewrite:** `browser.new_page(...)` becomes an explicit `new_context(...)`, then route registration, then `ctx.new_page()`.
- **Recording:** `record_har_path` is set per context, giving `PATH.cN.har` at `0600`. Every context is closed in `finally` so the HAR flushes.
- **Blocked hosts:**
  - The route handler writes one distinct marker line on stderr for each blocked host.
  - The parent consumes only those lines, deduplicates the hosts, and prints a single summary at the end.
  - Ordinary script stderr passes through to your terminal unchanged.
- **Timeout:** the modified script has `TIMEOUT_SECONDS = 300`, and a parent backstop kills it shortly after.
- **Inspection:**
  - The modified script is saved next to the HAR, or in the temp dir.
  - The diff is shown, and confirmation is required unless `--yes`.
  - Docs never present `--yes` as the default.
- **Incomplete runs:** any timeout, kill, crash, script error, or a missing, unreadable or empty HAR writes no `DEST` and exits non-zero.
- **Cleanup:** the temp dir is `0700` and removed in `finally`, unless `--har-out` is given.

## Package layout

- **`mite_convert/`** is modelled on `mite_recorder`. Its `__init__.py` has no imports.
  - `cli.py` uses `@command(__doc__)`, imports only stdlib plus `mite.cli.command` at module level, defers heavy imports, and maps `HarConversionError` to `CommandError`.
  - `har.py` is the moved `har_to_mite.py`, with jinja2 imported lazily. It keeps `select_requests`, the host report, and the kept-and-dropped header, and adds the redirect rule.
  - `codegen.py` holds the shared AST parse.
  - `playwright_target.py` and `browser_target.py` hold the two static targets.
  - `live.py` does the AST rewrite and the run.
- **Registration:** `convert = "mite_convert.cli:main"` replaces `har` on `pyproject.toml` l.124. Add `mite_convert` to the wheel packages, the coverage source and ruff known-first-party.
- **Extras:** `convert = ["jinja2"]` is new and jinja2 leaves `browser`, because `har_to_mite.py` is its only importer. `playwright = ["playwright"]` is new. `all` includes both. The comment at `pyproject.toml` l.79-80 is rewritten, and `checkCoreInstall.sh` must still pass.
- **mite_browser:** `har_to_mite.py` is deleted.

## Phases

**Gate G0.** Nothing in Phases 1-6 starts until the cli-rework PR merges. Then rebase onto the new HEAD and re-verify `@command`, `CommandError`, `_run_plugin_command`, the `mite --help` listing, and the "not available on this host" path.

**Phase 0: Spikes.**
1. **Cookies (short confirmation).** Persistence within a journey, and no leakage between journeys. Missing persistence is a stop-and-ask gate.
2. **Wrapper bug.** Confirm that sync methods such as `page.locator` fail inside the wrapper.
3. **Codegen fixtures.** At least 10 real captures in a scratch venv, with the Playwright version recorded, and per-method coverage.
4. **Containment check.** Confirm that redirect hops bypass routes, and that `service_workers="block"` works.
5. **HAR spike.** Check:
   - aborted and redirect entries;
   - `pageref` and `_resourceType`;
   - `postData`;
   - Cookie headers;
   - HAR loss on SIGKILL or an exception before close;
   - `record_har_path` on `new_page` versus an explicit context.
6. **Redirect support.** Review found that `adapt_request_kwargs` passes `allow_redirects=False` through, the wrapper forwards it, and `check_status_code` accepts a 3xx. Confirm this with one end-to-end test against a local server.
7. **Resolver cases.** About 24 `pytest_httpserver` cases for the browser-target resolver.
8. **Hints and separation.** Verify the `mite journey test` and `mite scenario test` options on the merged base. Read how the old template applied `separation_s`.

**Phase 1: mite_playwright wrapper fix.**
- Await only awaitable results, and wrap returned Locators and Pages so chains still emit metrics.
- Add gated runtime tests against a real page, skipped when playwright is missing.

**Phase 2: Package and HAR to mite_http.**
- Create `mite_convert` with the converter in `har.py`, and add the `convert` extra. The old `mite_browser/har_to_mite.py`, its tests and the `har` entry point stay untouched until Phase 3, so `mite har` keeps working in between.
- Emit `@mite_http` and `ctx.http`, with the constant block, the redirect rule, the kept-and-dropped header, `--include-static`, and `Secrets`. No browser output remains.
- Apply the Phase 0 cookie finding. Generate a **new** golden file under the `mite_convert` test path (for example `test/convert/`), and review the diff by hand. The old golden file `test/har/sample_journey.py` and the old tests are not touched in this phase.
- Tests, in a new test module for `mite_convert.har`: a cookie e2e test, a `pageref` test, and a test that secrets never appear. Also port the assertions that don't depend on output format from the old tests: host selection, the host report, `Secrets` handling and static filtering.
- This phase is demonstrated through the `mite_convert.har` API and its tests, since `mite convert` doesn't exist until Phase 3.
- Redirect tests, replayed against local listeners:
  - A cross-host redirect to an unlisted host: the unlisted listener gets zero hits.
  - A relative `Location` resolved against the request URL.
  - An allowed intermediate hop that redirects cross-host.
  - A chain with a missing intermediate hop: followed and noted as "redirect not verified".
  - A 304 is not treated as a redirect.
- Constant block test: separation, runtime journey length, and one `TARGET_TPS_cN` per journey.

**Phase 3: CLI, rename and packaging.**
- Write `cli.py` with the usage text, the matrix and the errors. Write DEST `0600`, and never overwrite.
- Update `pyproject.toml`, the tests, the docs and the changelog.
- **Atomic switch:** in this one step, replace the `har` entry point with `convert`, and delete `mite_browser/har_to_mite.py`, the old HAR tests (`test/test_har_to_mite.py`) and the old golden file together. The assertions that don't depend on output format were already ported in Phase 2, so no coverage is lost.
- Reinstall. `mite --help` must list `convert  (mite_convert.cli)`, and `mite har` must error as unknown.

**Phase 4: Static `--to=playwright`.**
- Use the AST to convert sync to async and replace the setup with the decorator-provided objects.
- Each context becomes its own `@mite_playwright` journey. Passwords map through `Secrets`.
- Unsupported calls become `raise NotImplementedError("unsupported codegen call: <source>")`. `--strict` aborts.
- Always unsupported: popups, `expect_popup`, `launch_persistent_context`.
- Print a conversion report on stderr.

**Phase 5: Live `--to=http` on a `.py`.**
1. **Pre-run checks.** Abort on an unsupported context form, an interactive pause, or a dynamic `goto` without `--allow-host`.
2. **AST rewrite** with the mechanisms above.
3. **Consent and diff.**
4. **Run.** Use `sys.executable`, the constant timeout, and the parent backstop. Check the HARs before writing anything.
5. **Convert.** Filter each context's HAR by the approved hosts, drop static assets unless `--include-static`, apply the redirect rule, and write one DEST. Print the blocked hosts, the redirects not followed, and the unverified redirects.
6. **Tests.**
   - Mocked subprocess with canned HARs.
   - Timeout, crash, SIGKILL, script error, empty HAR, and `page.pause` rejection.
   - Blocked-host summary: marker lines are consumed and deduplicated, and ordinary stderr is passed through and never mistaken for the report.
   - Gated real tests: a blocked host, a service worker blocked, an unsupported form abort, flush on exit, a missing Chromium, and DEST mode `0600`.

**Phase 5a: mite_browser fixes (separate ticket; lands before 5b).**
1. **Regression tests in the same ticket as the fix**, failing first and then passing. Pin the existing and new behaviour for:
   - an explicit POST;
   - an omitted method;
   - GET with existing query parameters in the action;
   - callers that alter fields before submit;
   - submit-control name and value.
2. **Form fixes:**
   - Handle `<input>` without `type`.
   - Add a submit-control argument to `Form.submit`, and send its name and value.
   - Default a method-less form to GET, and send GET fields as query parameters.
   - Read the initial checked or selected state and the textarea text.
   - Make the radio default the checked option, and add `check` and `uncheck` with correct disabled handling.
   - Fix `SelectField` options and default.
3. **Navigation fixes:** make `click_link` robust against `None`, `javascript:` and `#`, add title and URL helpers, and fix `embedded_res`, whose `_transaction_name` doesn't appear to exist.
4. **Docs and changelog:** add the missing `put`, `delete` and `head` to `docs/plugins/browser.md`. The GET default is listed under Breaking.

**Phase 5b: Static `--to=browser`.**
- **Corpus.** At least 10 recorded scripts against public server-rendered demo sites, covering login, search, multi-step form, checkbox and select form, link navigation, and CRUD-style flows. The site list and fixtures are fixed in the repo before anything is measured. JS-heavy SPAs form a separate negative-control set.
- **Metric and gate.**
  - A script passes if it converts with zero placeholders and the generated journey imports and runs once with no exception. The denominator is all corpus scripts.
  - Per-call coverage is a second metric. A repeatable script measures both, and the result is recorded in the ticket.
  - At least 70% is go. 40-70% is experimental, with a banner. Below 40% defer and ask the user.
- **Estimates.** The earlier 55-70% figure is a desk estimate, not a result. Public demo sites may not represent real systems.
- **Generated code.** It uses `@browser_decorator()` and `ctx.browser`, with an inlined resolver at the top. The resolver raises on ambiguity or no match, and never picks silently.
- **Unsupported placeholders:** hover, drag, `wait_for_*`, popups, `go_back`, `evaluate`, dialogs, upload, and most `expect`.
- **Tests.** Golden files, placeholders, `--strict`, e2e against static HTML, the ambiguity error, and `.first` and `.nth` chains.

**Phase 6: Wrap-up.**
- Run ruff (line length 79), mypy and the full pytest suite.
- Build the wheel and check `mite_convert` is included.
- Run `checkCoreInstall.sh` and `sphinx -W`.
- Nothing is committed.

## Tests

- **Exact messages.** Tests call `main([...])` and assert the exact `mite: ...` messages, including the multi-line host report.
- **Host selection.** `.har` with no `--allow-host`, with globs, with no match, and with `--include-static`.
- **Option errors.** `--allow-host` and `--include-static` with a static conversion.
- **Entry point.** Replace `test_mite_browser_registers_har` with a test asserting `commands["convert"] == "mite_convert.cli:main"` and that `"har"` is absent.
- **Help.**
  - The help test for `convert` has each option defined once.
  - No arguments exits non-zero.
  - `--help` works in a subprocess with jinja2, bs4 and playwright blocked.
- **Isolation.** An AST scan finds no module-level jinja2, bs4 or playwright import in `mite_convert`. `test_core_isolation.py` still passes.
- **DEST mode.** A test checks `0600` and no overwrite.
- **Gating.** Playwright-gated tests skip when playwright is missing.

## Docs

- **New and rewritten pages:**
  - `docs/plugins/convert.md` is modelled on `recorder.md`.
  - The "Plugin commands" example in `docs/components.rst` is rewritten.
  - `docs/har.md` is renamed or removed, with links fixed in the index toctree, `docs/plugins/index.md` and `docs/plugins/writing.md`.
  - `docs/plugins/browser.md`, `docs/plugins/playwright.md` and `mite_browser/README.md` are updated.
- **Content:**
  - The conversion diagram and a table of which route fits which input.
  - The extras and install hints.
  - `--allow-host` in both modes, with the quoting note.
  - The redirect rule.
  - The `SLEEP_TIME_S` and `TARGET_TPS_cN` constants.
  - The best-effort filtering explanation and the consent text.
  - The DEST `0600` rationale.
  - The `browser` target limits.
  - The CI TODO.
- **Removals:** the "why mite_browser is not a codegen target" note. `docs/environment.md` gets no entry.
- **Check:** `sphinx -W` must pass.

## CHANGELOG

- **Heading:** `#### feature/converters-4.0`, with a "Replaces earlier entries" block.
- **Replaces:** the `feature/stats-pipeline-4.0` statements that `mite har` is provided by `mite_browser.har_to_mite`, that it needs the browser extra, and that jinja2 moved to the browser extra.
- **Breaking:**
  - `mite har` is removed with no alias.
  - HAR output is mite_http only.
  - `mite_browser.har_to_mite` is gone.
  - jinja2 moved to the `convert` extra.
  - The mite_browser GET default: method-less forms default to GET, and GET forms submit fields as query parameters.
  - Generated journeys no longer follow a redirect to an unlisted host.
- **Added:** `mite convert`, the `.py` inputs, `--to`, `--allow-host`, `--include-static`, the live recording path, the `convert` and `playwright` extras, the wrapper fix, and the other mite_browser fixes.
- **Migration table:**

| Old | New |
|---|---|
| `mite har FILE OUT --host=H` | `mite convert --allow-host="H" FILE.har OUT` |
| `--host` repeated | `--allow-host="H1;H2"` |
| `--sleep-time` | edit `SLEEP_TIME_S` in the generated file |
| `mite_browser.har_to_mite` | `mite_convert.har` |
| browser-style HAR output | none; use `--to=browser` on a codegen `.py` |
| `pip install mite[browser]` for HAR conversion | `pip install mite[convert]` |

- **TODO:** a CI job with playwright and wider coverage is still to come.

## Rejected alternatives

- **A `har` alias,** and **subcommands.**
- **A custom dispatcher,** since `@command` already provides help and errors. This relies on gate G0.
- **A core `convert` command.**
- **Keeping the converter in `mite_browser`,** because importing it pulls in bs4.
- **A runtime resolver helper in `mite_browser`.** It is inlined instead.
- **`--sleep-time` and `--timeout` options,** replaced by editable constants.
- **A multi-context merge,** and **a stdout default for `DEST`.**
- **Leak detection, its sidecar and warning, and `route_web_socket`.** Out of scope by decision.
- **Containment hardening,** including an allow-listing proxy, Chromium `--host-resolver-rules`, and a container or network namespace. Out of scope by decision.
- **`route.fetch(max_redirects=0)`.** It goes through `APIRequestContext` with cookie and CORS differences, and the browser still follows a fulfilled 3xx without calling the handler.
- **Writing a partial DEST** from an incomplete run.
- **Regex parsing, or running an unmodified script.**

## Risks

- **G0 gating** delays everything. Re-verify the plugin API after the merge.
- **Host filtering is best effort.** Redirects and other requests can reach unlisted hosts during a live recording. Nothing stops them, and they are reported afterwards from the HAR. The consent text and docs say so.
- **Redirect rule.** An SSO login is not replayed unless the SSO host is allowed, so some recordings give a journey that doesn't complete a login, and later requests that depended on it may fail. The header names the host.
- **Unverified redirects (accepted risk).** When a recorded destination can't be established from the HAR (a missing hop, or no `redirectURL` or `Location`), the generated request follows it and the header notes it. A replay could then reach a host nobody approved. A reviewer recommended stopping at the 3xx instead, and the decision was to follow and note.
- **Incomplete runs.** A killed script probably loses its HAR, and no `DEST` is written.
- **HAR and DEST secrets.** The `0600` files help. A residual risk remains if `Secrets` misses a value, and with `--har-out` across several files.
- **Phase 5a is a breaking change** to an existing library, with no deprecation warning by decision. The regression tests pin old and new behaviour.
- **mite_browser coverage.** The desk estimate is not a result. The corpus is public demo sites and may not represent real systems. The gate follows real measurement.
- **Resolver ambiguity and state drift.** The resolver raises instead of guessing.
- **`;` in `--allow-host`** must be quoted. Docs and examples show quotes.
- **Wrapper recursion** may double-count metrics. Tests guard this.
- **No playwright in CI.** Gated tests don't run there, and a manual check is needed before release.
- **A new package** adds packaging surface. The wheel check covers it.
- **Codegen drift** between Playwright versions. Fixtures record the version.

## Unresolved dissent and open items

- **Open questions:** none. All earlier questions are resolved, and the containment-hardening ticket is closed as not wanted.
- **Review gap:** the final review gave Anthropic: approved, and OpenAI: `needs-revision`. A verification pass after the edits gave `needs-revision` from both on the golden-file handoff, which is now fixed. Every OpenAI issue was applied except one: it asked that an unverifiable redirect stop at the 3xx, and the decision is to follow and note (see Risks). OpenAI does not consider that blocking. Neither reviewer has seen the last edits.
- **Companion file:** `plans/MITE_CONVERTERS_SPEC_AND_TICKETS_2026-12-08.md` is stale and will be updated separately.
