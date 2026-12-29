# Convert

The `mite_convert` plugin turns recordings into runnable mite journeys. It
comes with mite, needs no extra, and adds the `mite convert` command.

```console
mite convert --allow-host=api.shop.example session.har journey.py
```

The command converts one or more HAR files to `mite_http` journeys and a
scenario, or a Playwright codegen script to a `mite_playwright` journey. Core mite never imports the plugin, and the plugin uses only the
standard library, so a plain `pip install mite` lists the command in
`mite --help`.

The command calls `mite_convert.har.har_convert_to_mite(file_names, dest,
hosts=None, include_static=False)` or
`mite_convert.playwright.playwright_convert_to_mite(script, dest)`, and you
can call them from Python too. Neither imports Playwright or BeautifulSoup:
a script is parsed, not run, so converting needs no browser.

For the options, the redirect rule, the settings in the generated file and
what the converter redacts, see {doc}`../convert`.
