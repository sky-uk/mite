# Convert

The `mite_convert` plugin turns recordings into runnable mite journeys. It
comes with mite, needs no extra, and adds the `mite convert` command.

```console
mite convert --allow-host=api.shop.example session.har journey.py
```

The command converts one or more HAR files to `mite_http` journeys and a
scenario. Core mite never imports the plugin, and the plugin uses only the
standard library, so a plain `pip install mite` lists the command in
`mite --help`.

The command calls `mite_convert.har.har_convert_to_mite(file_names, dest,
hosts=None, include_static=False)`, and you can call it from Python too. The
plugin imports neither Playwright nor BeautifulSoup, so converting a HAR
needs neither.

For the options, the redirect rule, the settings in the generated file and
what the converter redacts, see {doc}`../convert`.
