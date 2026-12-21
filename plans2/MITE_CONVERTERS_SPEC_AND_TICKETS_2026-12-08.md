# Mite converters: spec and tickets (draft, rewritten from the final plan)

Companion to `MITE_CONVERTERS_PLAN_2026-12-08.md`, which is the source of truth for details.

**Status: DRAFT, on hold.** Nothing starts until the `feature/cli-rework-4.0` PR merges into `mite-v4-major-release` (ticket 0). Not published to any tracker: none was configured, so these are local drafts. The test seams and the blocking edges are confirmed by the user. The split of the live recording work into tickets 7-10 is new and awaits confirmation. No tracker is used: these stay as a local draft, and `ready-for-agent` waits until ticket 0 is done. Every ticket is marked "not ready" until ticket 0 is done, so none carries `ready-for-agent`.

## Test seams (confirmed)

1. **The `mite convert` command entry.** All conversion and live-run behaviour, help, the removed `mite har` command, option and extra errors, and file output. Prior art: the existing HAR converter tests, which call the command with an argument list, compare generated files to golden files, and run generated journeys against a local test server.
2. **The `mite_playwright` decorator.** The wrapper fix. Prior art: the existing decorator test with a mocked Playwright.
3. **The `mite_browser` public API (Browser, Page, Form).** The prerequisite bug fixes. Prior art: the existing field and method tests, which have no form-submission coverage today.

Between the converter ticket and the command ticket, the converter is exercised through its own Python API, because the command doesn't exist yet.

# Spec

## Problem Statement

The current `mite har` command turns a browser-recorded HAR into a mite_browser journey, but a HAR only records network calls, so a journey that tries to behave like a browser is of little use. A HAR should become a plain HTTP journey. Separately, users who record a test with Playwright have no way to turn that recording into a Mite test, and there is no safe, simple way to go from a recording to a runnable load test.

## Solution

`mite har` becomes `mite convert`, one command that takes a source file and a destination. A HAR converts to an HTTP journey, keeping only the hosts the user chose. A Playwright Python recording converts to a Playwright journey, or for simple server-rendered flows to a browser journey. A recording can also be replayed live in a real browser to capture a HAR, which is then converted to an HTTP journey. Redirects to hosts the user didn't choose are not followed in the generated journey.

## User Stories

1. As a performance engineer, I want `mite convert` to turn a HAR into an HTTP journey, so that the generated test reflects the real network traffic.
2. As a performance engineer, I want the old `mite har` command gone, so that there is one clear entry point.
3. As a performance engineer, I want to name the hosts to keep, so that analytics and CDN traffic never end up in my load test.
4. As a performance engineer, I want a clear host report when I forget to name hosts, so that I can see what the recording contains and choose.
5. As a performance engineer, I want to list several hosts in one option, including wildcard patterns, so that I don't repeat the option.
6. As a performance engineer, I want static assets dropped by default and an option to keep them, so that journeys stay small unless I need them.
7. As a performance engineer, I want the generated file to list the kept and dropped hosts, so that I can audit what the journey does.
8. As a performance engineer, I want secrets in a HAR replaced by configuration keys, so that credentials never land in generated files.
9. As a performance engineer, I want cookies to carry across requests in a journey, so that login flows work.
10. As a performance engineer, I want the request spacing to be a constant at the top of the generated file, so that I can change it without re-converting.
11. As a performance engineer, I want to switch that spacing to the recorded gaps, so that the journey follows the original timing.
12. As a performance engineer, I want a target rate per journey as an editable constant, so that each recorded session gets its own load.
13. As a performance engineer, I want the journey length computed when the file runs, so that editing the spacing doesn't leave a stale value.
14. As a performance engineer, I want a redirect to a host I didn't choose to not be followed in the replay, so that my load test never hammers someone else's login service.
15. As a performance engineer, I want the generated file to name the redirects it did not follow, so that I know why a login flow might not complete.
16. As a performance engineer, I want redirects I can't verify from the HAR followed but marked in the file, so that I can review them.
17. As a performance engineer, I want a redirect within my chosen hosts followed as before, so that normal flows keep working.
18. As a tester, I want to convert a Playwright Python recording into a Playwright journey, so that I can load test what I recorded.
19. As a tester, I want each browser context in my recording to become its own journey, so that separate sessions stay separate.
20. As a tester, I want unsupported actions to fail loudly at run time with the source line, so that a converted script never silently skips a step.
21. As a tester, I want a strict mode that stops conversion at the first unsupported action, so that I find gaps before running.
22. As a tester, I want a report on screen of what was supported and what was replaced by a placeholder, so that I see what the conversion dropped.
23. As a tester, I want ordinary chained locator calls to work in Playwright journeys, so that real recordings run.
24. As a tester, I want passwords in a recording turned into configuration keys, so that they aren't hard-coded.
25. As a tester, I want to convert simple form-and-link flows to a browser journey, so that I get a lightweight test with no real browser.
26. As a tester, I want the browser journey to be self-contained, so that it runs without extra helper code.
27. As a tester, I want an ambiguous element match to raise an error listing the candidates, so that the journey never clicks the wrong thing.
28. As a tester, I want actions that need JavaScript reported as unsupported, so that I know a browser journey can't do them.
29. As a tester, I want to replay my recording live and get a HAR automatically, so that I don't capture one by hand.
30. As a tester, I want to see a diff of the script that will run, so that I know what changed from my original.
31. As a tester, I want a clear warning that the replay runs arbitrary code, filtering is best effort, and the HAR holds credentials, so that I decide knowingly.
32. As a tester, I want the replay to refuse to run without a terminal unless I say yes, so that it never runs by accident in a pipeline.
33. As a tester, I want requests to hosts I haven't approved blocked during the replay where possible, so that a test does less damage by default.
34. As a tester, I want blocked hosts listed at the end, so that I can allow the ones I need.
35. As a tester, I want to extend the approved hosts with one option, so that SSO and CDN hosts can be allowed deliberately.
36. As a tester, I want a script with a dynamic navigation address refused unless I name hosts, so that approval stays explicit.
37. As a tester, I want the replay to refuse recordings with unsupported browser setups or manual pauses, so that it never hangs waiting for a person.
38. As a tester, I want a replay that times out, crashes or records nothing to write no output, so that I never get a journey from an incomplete recording.
39. As a tester, I want an option to keep the recorded HAR files, one per context, so that I can inspect them.
40. As a security-minded user, I want kept HARs and the generated file to be private to me and never overwritten, so that credentials stay protected.
41. As a security-minded user, I want temporary files removed after every run, so that nothing sensitive lingers.
42. As a user, I want `mite convert --help` and each error to be a short one-line message, so that mistakes are easy to fix.
43. As a user, I want help to work without optional extras installed, so that I can discover the tool first.
44. As a user, I want a message naming the extra to install when a dependency is missing, so that I can fix it quickly.
45. As a user, I want a message when the browser binary is missing, so that I know to install it.
46. As a user, I want `mite --help` to list the command automatically, so that I can find it.
47. As a maintainer, I want core Mite free of converter dependencies, so that core-only installs keep working.
48. As a maintainer, I want the forms of the browser plugin to behave like HTML (GET by default, submit control sent, checkbox and select state read), so that converted flows and existing journeys behave correctly.
49. As a maintainer, I want the changelog to flag every breaking change with a migration table, so that upgraders are warned.

## Implementation Decisions

- **One command.** `mite convert` takes a source and a required destination, and infers the input from the extension. A target option chooses HTTP, Playwright or browser output. There are no subcommands and no alias for the old name.
- **Options.** Target, a strict switch, one hosts option (separated by semicolons, wildcards allowed), a confirmation-skip switch, a keep-HARs path, and an include-static switch. Spacing and the replay time limit are constants in the generated or modified file, not options.
- **Hosts option, one meaning in both modes.** For a HAR it is required: with none, nothing is written and a host report is printed. For a live replay it extends the default approved hosts, which are the literal navigation addresses. It is also required when a script navigates to a non-literal address.
- **Redirect rule.** Every hop of a redirect chain is checked. A redirect to an unlisted host is kept as its first request that does not follow, expecting the recorded 3xx. A redirect within chosen hosts is followed. A redirect whose destination can't be verified from the HAR is followed and marked. The journey carries on with later requests, and the exit status is 0. A server can change a redirect after recording, which the docs state.
- **HTTP journeys only from HARs.** The previous browser output is removed. The generated file has editable constants for spacing and a per-journey target rate, with the recorded gaps embedded, and computes journey length when it runs. One journey per context lives in one file with a scenario entry each.
- **New plugin package.** The command lives in a new plugin modelled on the recorder plugin, built with the rework branch's command decorator so it gets one-line errors and global options. Heavy imports are deferred. The converter moves out of the browser plugin, and jinja2 moves to a new `convert` extra, alongside a new `playwright` extra.
- **Static conversions parse, never run.** Playwright recordings are parsed without importing Playwright. Unsupported calls become placeholders that raise at run time naming the source line, and the strict switch aborts instead. Each context becomes its own journey, and a report is printed on stderr.
- **Live replay.** It runs the user's own script, modified. Only two browser-creation forms are supported, and interactive pauses or unsupported forms abort before running. The script is rewritten to create an explicit context, route requests through a host filter, block service workers, record one HAR per context, and close each context so the HAR is written. A diff and a consent prompt come first. Filtering is best effort and not containment, and the consent text and docs say so. There is no leak detection and no hardening ticket.
- **Failure rule.** A timeout, kill, crash, script error, or a missing, unreadable or empty HAR writes no output and exits non-zero. Output and kept HARs are written private and never overwrite.
- **Blocked-host report.** The filter writes distinct marker lines on stderr. The parent summarises only those and passes other output through.
- **Playwright wrapper fix.** The wrapper awaits only awaitable results and wraps returned locators and pages so chains work and metrics are not double-counted.
- **Browser plugin fixes, before the browser target.** Handle inputs without a type, send the chosen submit control, default method-less forms to GET and send GET fields as query parameters, read initial checked, selected and textarea state, fix radio defaults, checkbox serialisation and select options, make link clicking robust, add title and URL helpers, and fix embedded resources. The GET change is breaking with no deprecation warning, and its regression tests land with the fix.
- **Browser target gate.** Measured after those fixes on at least ten recordings of public server-rendered demo sites. A script passes if it converts with no placeholders and its journey runs once without an exception. Seventy percent or more is go, forty to seventy is experimental, below forty is deferred and the user is asked.
- **Gate on the rework.** All work waits for the CLI rework to merge, then rebases and re-verifies the plugin API.

## Testing Decisions

- A good test asserts external behaviour only: generated files, exit statuses, exact one-line messages, and what a generated journey does when run against a local server.
- Seams are the command entry, the Playwright decorator, and the browser plugin's public API, as listed above. Between the converter and command tickets, the converter's own API is the seam.
- Conversion and help tests run without Playwright. Live-replay and wrapper tests are gated and skip when Playwright is missing. A CI job for them is a recorded TODO.
- Prior art: the existing HAR converter tests (golden files, generated journeys against a local server), the plugin command tests (exact messages, help for each command), the core isolation test, and the existing browser plugin tests.
- Regression tests for the browser plugin's form behaviour are written first, in the same ticket as the fix, failing and then passing.

## Out of Scope

- JavaScript recordings, and a trace-based path.
- A `har` alias.
- Containment, hardening, an allow-listing proxy, and leak detection.
- A CI job for Playwright, tracked as a TODO.
- Merging several contexts' HARs into one journey.
- A consumer check for the old command, which the user said nothing uses.

## Further Notes

- On hold until the CLI rework merges, then rebase and run a couple more review cycles.
- Accepted risk: following unverifiable redirects can reach a host nobody approved. One reviewer wanted these to stop, and the decision is to follow and note.
- The 55-70% browser-target figure is a desk estimate, not a result.

# Tickets (4 and 5 stay separate; live recording split into 7-10)

Blocking edges use the numbers below. Ticket 0 gates everything. Frontier after 0: tickets 1, 2 and 11.

## 0: Rebase the plan on the CLI rework

**What to build:** the plan re-checked against the merged base: the command decorator, the plugin command listing, the not-available message, and the packaging patterns. Two more review cycles follow.

**Blocked by:** the CLI rework PR merging into the release branch.

**Status:** not ready

- [ ] The plugin API assumptions in the plan are re-verified on the new HEAD
- [ ] Two more review cycles are run and findings are folded into the plan
- [ ] The spec and tickets are regenerated if anything changed

## 1: Spike: cookies, wrapper bug, redirect passthrough, hints

**What to build:** confirmed facts about the HTTP plugin and the Playwright wrapper that later tickets rely on.

**Blocked by:** 0

**Status:** not ready

- [ ] Cookies persist across requests in a journey, and don't leak into the next journey (missing persistence stops the work and asks the user)
- [ ] A request told not to follow redirects returns the 3xx with its status accepted by the status check
- [ ] The wrapper's failure on synchronous locator calls is reproduced
- [ ] The current scenario and journey run options are recorded, and how the old converter applied request spacing

## 2: Spike: recordings, HAR behaviour and filtering

**What to build:** real recordings and facts about what the HAR and the browser actually do.

**Blocked by:** 0

**Status:** not ready

- [ ] At least ten real Playwright recordings are captured, each with its Playwright version, and the methods used are counted
- [ ] A real HAR shows aborted and redirect entries, page grouping, resource types, request bodies and cookie headers
- [ ] The behaviour of a killed script's HAR and of a browser created without an explicit context is recorded
- [ ] Redirect hops are confirmed to bypass route filtering, and blocking service workers is confirmed to work

## 3: Fix Playwright wrapper chaining

**What to build:** ordinary recorded locator chains run in a Playwright journey and still emit metrics.

**Blocked by:** 1

**Status:** not ready

- [ ] Chained calls such as a role locator followed by a click work against a real page
- [ ] Metric names are unchanged and not double-counted
- [ ] Tests skip when Playwright is not installed

## 4: HAR to HTTP journey converter

**What to build:** a converter, usable through its own API, that turns a HAR into an HTTP journey file with host filtering, the redirect rule and the editable constants. The old command keeps working untouched.

**Blocked by:** 1

**Status:** not ready

- [ ] Only requests to the chosen hosts are kept, and the header lists kept and dropped hosts and dropped static assets
- [ ] A missing host choice writes nothing and returns the host report
- [ ] A redirect to an unlisted host does not follow in a replay and the unlisted host gets no hits; an unverifiable redirect is followed and marked; a missing hop, a relative location and a 304 are each covered
- [ ] Spacing, recorded gaps, a target rate per journey and a journey length computed at run time all work
- [ ] Secrets never appear in the output and cookies carry across requests
- [ ] New golden and tests exist for the new converter; the old golden file, tests and command are unchanged
- [ ] The `convert` extra is added

## 5: `mite convert` for HARs, replacing `mite har`

**What to build:** the `mite convert` command for HAR sources, replacing `mite har`, with its help, errors, docs and changelog.

**Blocked by:** 4

**Status:** not ready

- [ ] `mite convert` converts a HAR with the exact one-line errors from the plan, and the multi-line host report
- [ ] The destination is written private and never overwritten
- [ ] The command is listed in `mite --help`, help works without optional extras, and each option is defined once
- [ ] The old command, its module, its tests and its golden file are removed together; `mite har` fails as unknown
- [ ] Docs are rewritten and the docs build passes; the changelog marks the removals and the new output as breaking with a migration table

## 6: Playwright recording to Playwright journey

**What to build:** `mite convert` turns a recorded Playwright script into a Playwright journey, one journey per context, with placeholders and a report.

**Blocked by:** 2, 3, 5

**Status:** not ready

- [ ] Supported calls from the real recordings convert, and each context becomes its own journey and scenario entry
- [ ] Unsupported calls become run-time placeholders naming the source line, and the strict switch stops at the first one
- [ ] A report of supported and replaced calls is printed on stderr
- [ ] Passwords map to configuration keys
- [ ] Conversion tests run without Playwright, and a gated test runs a generated journey

## 7: Live recording, happy path

**What to build:** `mite convert --to=http` replays a recorded script with one browser context in a real browser, records its HAR, and writes an HTTP journey, with the diff and the consent prompt before anything runs. It is not released to users on its own: the live path is enabled only when tickets 7 to 10 are all done.

**Blocked by:** 2, 5, 6

**Status:** not ready

- [ ] A script with one explicit browser context is rewritten to record a HAR and to close the context so the HAR is written
- [ ] The diff against the original script is shown, the consent text states that the script runs arbitrary code, that filtering is best effort, and that the HAR holds credentials, and nothing runs until the user confirms
- [ ] With no terminal and no confirmation switch the command refuses with the exact message
- [ ] The HAR is converted with the approved hosts being the literal navigation addresses, the redirect rule applies, and one journey is written
- [ ] The output is written private and never overwritten, and temporary files are removed on success and on failure
- [ ] A missing Playwright extra and a missing browser binary each give the exact one-line message
- [ ] A gated real test records a local server and converts the result

## 8: Live recording, host policy

**What to build:** the live replay blocks requests to hosts the user hasn't approved where it can, lets the user approve more hosts, and reports what was blocked.

**Blocked by:** 7

**Status:** not ready

- [ ] Requests to unapproved hosts are blocked by a route filter installed before any page exists, and service workers are blocked
- [ ] One hosts option extends the approved set, with semicolons and wildcards, and an invalid entry gives the exact message
- [ ] A script that navigates to a non-literal address is refused unless hosts are given
- [ ] The filter writes one distinct marker line per blocked host, the parent prints a single deduplicated summary, and other script output passes through unchanged and is never mistaken for the report
- [ ] Gated real tests cover a blocked host, a blocked service worker and an allowed extra host
- [ ] The docs and consent text state that filtering is best effort and that redirects can still reach other hosts

## 9: Live recording, failures and pre-run checks

**What to build:** the live replay refuses what it can't record and never writes output from an incomplete recording.

**Blocked by:** 7

**Status:** not ready

- [ ] Unsupported browser setups and interactive pauses abort before anything runs, naming the file and line
- [ ] The modified script has a time limit constant, and a parent backstop kills a script that outlives it
- [ ] A timeout, kill, crash, script error, or a missing, unreadable or empty HAR writes no output and exits non-zero with the exact message
- [ ] Gated or mocked tests cover each failure, including a killed script and an empty HAR

## 10: Live recording, several contexts and kept HARs

**What to build:** a recording with several browser contexts, or a page created without an explicit context, produces one journey per context, and the user can keep the recorded HARs.

**Blocked by:** 7

**Status:** not ready

- [ ] A page created without an explicit context is rewritten to use one
- [ ] Each context records its own HAR, each is converted separately, and one file holds a journey and a scenario entry per context
- [ ] Two contexts with separate cookies give two journeys whose cookies do not cross
- [ ] The keep-HARs option writes one file per context, private, and refuses to overwrite any existing one
- [ ] Mocked and gated tests cover two contexts and the kept files

## 11: Browser plugin form and link fixes

**What to build:** the browser plugin behaves like HTML for forms and links, so converted flows and existing journeys work.

**Blocked by:** 0

**Status:** not ready

- [ ] Regression tests for explicit POST, omitted method, GET with an existing query, field changes before submit and the chosen submit control are written first and fail, then pass with the fixes
- [ ] Inputs without a type, initial checked, selected and textarea state, radio defaults, checkbox serialisation and select options are fixed
- [ ] Link clicking handles missing links, script links and fragment links, and title and URL helpers exist
- [ ] Embedded resources no longer fail, and the missing request verbs are documented
- [ ] The GET change is recorded as breaking

## 12: Spike: browser target coverage gate

**What to build:** a measured decision on whether the browser target ships.

**Blocked by:** 2, 11

**Status:** not ready

- [ ] At least ten recordings of public server-rendered demo sites are fixed in the repo before measuring, plus a separate set of script-heavy sites as a control
- [ ] A repeatable script reports the share of scripts that convert with no placeholders and run once without an exception, and per-call coverage
- [ ] About twenty-four resolver cases against static pages are run
- [ ] The decision is recorded: seventy percent or more go, forty to seventy experimental, below forty deferred and the user asked

## 13: Playwright recording to browser journey

**What to build:** `mite convert --to=browser` turns simple form-and-link recordings into self-contained browser journeys.

**Blocked by:** 6, 12 (go or experimental)

**Status:** not ready

- [ ] Navigation, links, fields, checkboxes, selects and submits convert, with an embedded resolver
- [ ] An ambiguous or missing match raises an error listing the candidates
- [ ] Unsupported actions become placeholders and the strict switch stops at the first one
- [ ] An experimental banner appears if the gate says so
- [ ] Generated files run with only the browser extra installed
- [ ] Docs describe the limits

## 14: Wrap-up verification

**What to build:** the whole change checked together before release.

**Blocked by:** 5, 6, 8, 9, 10, 11, 13 (or 12 if the target is deferred)

**Status:** not ready

- [ ] Lint, type checks and the full test suite pass, and core isolation still passes
- [ ] The wheel includes the new package, and the core-only install check passes
- [ ] The docs build passes
- [ ] The live path has had a manual check with a real browser, since CI doesn't run it

## Open questions

- Is the split of the live recording work into tickets 7 to 10 the right size? Tickets 8, 9 and 10 can run in parallel after 7.
