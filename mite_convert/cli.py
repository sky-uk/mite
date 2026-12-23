"""\
Convert browser HAR recordings into a runnable mite journey file

Reads the requests in each SOURCE to the hosts you allow and writes one
mite_http journey per SOURCE, and a scenario, to DEST. DEST must not exist.
The result is a starting point: review it, and check it for credentials
before you share or commit it.

Usage:
    mite convert [options] SOURCE_AND_DEST...

Arguments:
    SOURCE_AND_DEST  One or more .har recordings, then the journey file to
                     write: SOURCE... DEST

Options:
    --allow-host=HOSTS  The hosts to keep, separated by commas. Globs work; quote them in a shell. Without this option nothing is written, and the hosts in SOURCE are listed
    --include-static    Keep static assets and CORS preflights
    --to=TARGET         The kind of journey to write: http, playwright or browser. A .har source needs http, the default

Examples:
    mite convert --allow-host=api.example.com,www.example.com session.har journey.py
    mite convert --allow-host='*.example.com' session.har journey.py
    mite convert --allow-host=www.example.com user1.har user2.har journey.py

See docs/convert.md.
"""

from pathlib import Path

from mite.cli.command import CommandError, command

from .har import HarConversionError, har_convert_to_mite

TARGETS = ("http", "playwright", "browser")


def _hosts(value):
    return [host for host in (part.strip() for part in value.split(",")) if host]


@command(__doc__)
def main(opts):
    paths, target = opts["SOURCE_AND_DEST"], opts["--to"]
    if target is not None and target not in TARGETS:
        raise CommandError(f"--to must be http, playwright or browser, got '{target}'")
    if len(paths) < 2:
        raise CommandError("give at least one SOURCE and a DEST")
    *sources, dest = paths

    for source in sources:
        suffix = Path(source).suffix.lower()
        if suffix == ".py":
            raise CommandError(
                "converting a codegen .py script is not available yet; only a"
                " .har source can be converted"
            )
        if suffix != ".har":
            raise CommandError(
                f"cannot infer input type from '{source}'; expected .har or .py"
            )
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
