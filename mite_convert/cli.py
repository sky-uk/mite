"""\
Convert a recording into a runnable mite journey file

A .har source gives one mite_http journey per HAR, keeping the requests to
the hosts you allow. A Playwright codegen script (.py, recorded with the
python-async target) gives a mite_playwright journey. DEST must not
exist. The result is a starting point: review it, and check it for
credentials before you share or commit it.

Usage:
    mite convert [options] SOURCE_AND_DEST...

Arguments:
    SOURCE_AND_DEST  The sources, then the journey file to write: one or
                     more .har files, or one .py script, then DEST

Options:
    --allow-host=HOSTS  The hosts to keep from a HAR, separated by commas. Globs work; quote them in a shell. Without this option nothing is written, and the hosts in SOURCE are listed
    --include-static    Keep static assets and CORS preflights from a HAR
    --to=TARGET         The kind of journey to write: http for a .har, playwright for a .py. The default follows the source. browser is not available yet

Examples:
    mite convert --allow-host=api.example.com,www.example.com session.har journey.py
    mite convert --allow-host='*.example.com' session.har journey.py
    mite convert --allow-host=www.example.com user1.har user2.har journey.py
    mite convert codegen.py journey.py

See docs/convert.md.
"""

from pathlib import Path

from mite.cli.command import CommandError, command

from .har import HarConversionError, har_convert_to_mite

TARGETS = ("http", "playwright", "browser")


def _hosts(value):
    return [host for host in (part.strip() for part in value.split(",")) if host]


def _convert_script(opts, source, dest, target):
    if target == "browser":
        raise CommandError(
            "--to=browser is not available yet; use --to=playwright, or"
            " record a HAR with the script and convert that to http"
        )
    if target == "http":
        raise CommandError(
            "a script converts to playwright only; to get http requests,"
            " record a HAR with it (see docs/convert.md) and convert the HAR"
        )
    if opts["--allow-host"] or opts["--include-static"]:
        raise CommandError("--allow-host and --include-static apply to a .har only")
    # Deferred, so converting a HAR never loads the script converter
    from .playwright import playwright_convert_to_mite

    try:
        conversion = playwright_convert_to_mite(source, dest)
    except OSError as error:
        raise CommandError(
            f"cannot read {error.filename or source}: {error.strerror or error}"
        ) from error
    except HarConversionError as error:
        raise CommandError(str(error)) from error
    print(
        f"Wrote a journey with {conversion.steps}"
        f" step{'s' if conversion.steps != 1 else ''} to {dest}.\n"
        "Check it for credentials before you share or commit it."
    )


@command(__doc__)
def main(opts):
    paths, target = opts["SOURCE_AND_DEST"], opts["--to"]
    if target is not None and target not in TARGETS:
        raise CommandError(f"--to must be http, playwright or browser, got '{target}'")
    if len(paths) < 2:
        raise CommandError("give at least one SOURCE and a DEST")
    *sources, dest = paths

    suffixes = set()
    for source in sources:
        suffix = Path(source).suffix.lower()
        if suffix not in (".har", ".py"):
            raise CommandError(
                f"cannot infer input type from '{source}'; expected .har or .py"
            )
        suffixes.add(suffix)
    if ".py" in suffixes:
        if len(sources) > 1:
            raise CommandError("give one .py script, on its own")
        return _convert_script(opts, sources[0], dest, target)

    if target not in (None, "http"):
        raise CommandError(
            "a HAR has no page; --to=playwright and --to=browser need a"
            " codegen .py script"
        )
    allow_host = opts["--allow-host"]
    try:
        conversion = har_convert_to_mite(
            sources,
            dest,
            hosts=_hosts(allow_host) if allow_host else None,
            include_static=opts["--include-static"],
        )
    except OSError as error:
        raise CommandError(
            f"cannot read {error.filename or sources[0]}: {error.strerror or error}"
        ) from error
    except HarConversionError as error:
        raise CommandError(str(error)) from error

    n_journeys = len(conversion.journeys)
    print(
        f"Wrote {len(conversion.requests)} requests in {n_journeys}"
        f" journey{'s' if n_journeys != 1 else ''} to {dest}.\n"
        "Check it for credentials before you share or commit it."
    )
