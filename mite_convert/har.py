"""Convert a browser HAR recording into runnable ``mite_http`` journeys.

Each HAR becomes one journey, ``journey_c0``, ``journey_c1`` and so on, in a
single generated file with a ``scenario()`` entry per journey. Only requests
to hosts the caller names are kept, and redirects are checked hop by hop, so a
replay doesn't reach an unlisted host through a verified redirect. An
unverified redirect is followed and noted in the header. Request values that
look like credentials or personal data are replaced by configuration lookups.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote_plus, urldefrag, urljoin, urlsplit

from jinja2 import Template

logger = logging.getLogger(__name__)

# Methods available on ctx.http
SUPPORTED_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

# Chrome's _resourceType values that are page assets or browser-generated
# (CORS preflight) rather than application calls
STATIC_RESOURCE_TYPES = {
    "preflight",
    "image",
    "font",
    "stylesheet",
    "script",
    "media",
    "manifest",
    "texttrack",
}
# Fallback for HARs without _resourceType
STATIC_MIME_PREFIXES = (
    "image/",
    "font/",
    "audio/",
    "video/",
    "text/css",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
)

# Content-Length is recomputed for the replayed body. Cookies are dropped
# because ctx.http keeps a cookie jar per journey that fills from Set-Cookie,
# so replaying the recorded values would fight the server's fresh ones.
DROPPED_HEADERS = {"cookie", "content-length"}
SENSITIVE_HEADERS = {"authorization", "proxy-authorization"}
SENSITIVE_NAME_PARTS = (
    "token",
    "auth",
    "secret",
    "session",
    "password",
    "passwd",
    "apikey",
    "api-key",
    "api_key",
)
SENSITIVE_BODY_KEY_PARTS = SENSITIVE_NAME_PARTS + ("email",)
# Short words that would over-match as substrings ("postcode", "keyboard",
# "design") so they count only as a whole name or as a whole word of a
# snake_case, kebab-case or camelCase name: OAuth "code", signatures, CSRF
# and one-time codes, bare "key".
SENSITIVE_WHOLE_NAMES = {"code", "key"}
SENSITIVE_SEGMENTS = {
    "csrf",
    "xsrf",
    "otp",
    "sig",
    "signature",
    "verifier",
    "jwt",
    "pwd",
}
_SEGMENT_SPLIT = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])")
# The lookbehind starts a match only at the start of a run of local-part
# characters; without it a long run with no "@" is rescanned from every
# position, which is quadratic.
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# The converter replaces every occurrence of a secret value found under a
# sensitive name. Values shorter than this are replaced only at the place they
# were found, because "true" or "stream" elsewhere would match unrelated text.
# Email addresses are replaced everywhere at any length.
MIN_SECRET_LENGTH = 8

# A redirect chain longer than this is treated as a loop. Browsers stop at
# 20 as well.
MAX_REDIRECT_HOPS = 20

# The statuses accepted from a replay that follows a redirect the converter
# couldn't trace. The plan doesn't give an expected status here, and the final
# page of an untraced chain is unknown, so any 2xx passes.
UNVERIFIED_EXPECTED_STATUS = "range(200, 300)"

# Values are pre-rendered as Python expressions so HAR data stays valid Python
TEMPLATE = Template(
    "    async with ensure_fixed_separation({{separation}}):\n"
    "        async with ctx.transaction({{name}}):\n"
    "            resp = await ctx.http.{{method}}(\n"
    "                {{url}},\n"
    "                headers={{headers}},\n"
    "{{body}}"
    "{{redirects}}"
    "            )\n"
    "            check_status_code(resp, {{expected_status}})\n"
    "\n",
    keep_trailing_newline=True,
)


class HarConversionError(Exception):
    """The HAR can't be converted as requested.

    The message tells the user what to do. It carries no ``mite: `` prefix;
    the command adds it.
    """


@dataclass
class Request:
    """One request of a journey, ready to render."""

    entry: dict[str, Any]
    method: str
    url: str
    headers: dict[str, str]
    body: str | None
    expected_status: str  # a Python expression, rendered as is
    follow_redirects: bool
    page_no: int
    page_title: str
    mime_type: str = ""  # of the body, to tell a multipart body from text


@dataclass
class Redirect:
    """A recorded redirect that the replay handles specially."""

    method: str
    url: str
    status: int
    host: str = ""  # the unlisted destination host, for redirects not followed


@dataclass
class Journey:
    """What was selected from one HAR."""

    source_name: str
    requests: list[Request] = field(default_factory=list)
    dropped_hosts: Counter[str] = field(default_factory=Counter)
    dropped_static: int = 0
    not_followed: list[Redirect] = field(default_factory=list)
    not_verified: list[Redirect] = field(default_factory=list)
    # Names of cookies sent on a request that no earlier replayed response
    # set, so they came from before the recording. Replay can't supply them.
    initial_cookies: list[str] = field(default_factory=list)
    gaps_s: list[float] = field(default_factory=list)


@dataclass
class Conversion:
    """The result of a conversion: the journeys that were written."""

    journeys: list[Journey]

    @property
    def requests(self) -> list[Request]:
        return [r for journey in self.journeys for r in journey.requests]


def _started_at(entry: dict[str, Any]) -> datetime:
    value = entry.get("startedDateTime")
    try:
        return datetime.fromisoformat(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        # repr keeps the message on one line whatever the HAR holds
        raise HarConversionError(
            f"a HAR entry has an invalid startedDateTime {_clean(repr(value))};"
            " nothing was written"
        ) from None


def _status(entry: dict[str, Any]) -> int:
    return entry["response"].get("status") or 0


def _netloc(url: str) -> str:
    """The host and port of a URL, without any ``user:password@``."""
    return urlsplit(url).netloc.rpartition("@")[2].lower()


def _clean(text: str) -> str:
    """``text`` on one line, safe to put after a ``#``.

    HAR values are untrusted. A line break, or any other control or format
    character, would end the comment and let the rest run as code, so each is
    replaced. This covers U+2028, U+2029 and U+0085, which Python and many
    editors also treat as line breaks.
    """
    return "".join(
        "?"
        if unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp")
        else c
        for c in text
    )


def host_allowed(url: str, patterns: Iterable[str]) -> bool:
    """Tell whether a URL's host matches a glob pattern.

    The host matches with or without its port, case-insensitively.

    Args:
        url: the URL to check.
        patterns: globs such as ``*.example.com`` or ``mon.example:8000``.

    Returns:
        True if any pattern matches.

    Example:
        >>> host_allowed("https://api.shop.example/a", ["*.shop.example"])
        True
        >>> host_allowed("https://shop.example.evil.test/a", ["shop.example"])
        False
    """
    parts = urlsplit(url)
    candidates = {_netloc(url), (parts.hostname or "").lower()}
    return any(fnmatch(c, p.lower()) for c in candidates for p in patterns)


class _HostMatcher:
    """``host_allowed`` with the answer cached per host.

    A HAR has few hosts and many requests, so matching each distinct host once
    keeps the walk linear in the number of entries.
    """

    def __init__(self, patterns: Iterable[str]) -> None:
        self._patterns = [p.lower() for p in patterns]
        self._cache: dict[str, bool] = {}

    def __call__(self, url: str) -> bool:
        netloc = _netloc(url)
        if netloc not in self._cache:
            self._cache[netloc] = host_allowed(url, self._patterns)
        return self._cache[netloc]


def is_static(entry: dict[str, Any]) -> bool:
    """Tell whether an entry is a page asset or a CORS preflight."""
    resource_type = entry.get("_resourceType")
    if resource_type is not None:
        return resource_type in STATIC_RESOURCE_TYPES
    mime = entry["response"].get("content", {}).get("mimeType", "").lower()
    return mime.startswith(STATIC_MIME_PREFIXES)


def set_request_headers_dict(entry: dict[str, Any]) -> dict[str, str]:
    """The recorded request headers worth replaying."""
    # ":"-prefixed names are HTTP/2 pseudo-headers, generated by the client
    return {
        header["name"]: header["value"]
        for header in entry["request"]["headers"]
        if header["name"].lower() not in DROPPED_HEADERS
        and not header["name"].startswith(":")
    }


def is_sensitive_name(
    name: str, parts: tuple[str, ...] = SENSITIVE_NAME_PARTS
) -> bool:
    lowered = name.lower()
    return (
        lowered in SENSITIVE_HEADERS
        or lowered in SENSITIVE_WHOLE_NAMES
        or any(part in lowered for part in parts)
        or any(
            segment.lower() in SENSITIVE_SEGMENTS
            for segment in _SEGMENT_SPLIT.split(name)
        )
    )


def _slug(name: str) -> str:
    return re.sub(r"[^0-9a-z]+", "_", name.lower()).strip("_") or "value"


@dataclass(frozen=True)
class _Ref:
    """A secret read from config at run time."""

    key: str
    # "raw" as is, "quote" percent-encoded for a URL or form, "json" as a
    # JSON string literal
    mode: str = "raw"


@dataclass(frozen=True)
class _Code:
    """A ready-made Python expression."""

    code: str


_Part = str | _Ref | _Code
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_FOLLOWED_BY_COLON = re.compile(r"\s*:")
# Characters that can continue a form or query value or name; a short secret
# only matches when it stands alone
_VALUE_CHARS = r"[\w%.~+-]"


@dataclass
class Secrets:
    """Maps values seen in the recording to config keys used in the script.

    Long values and email addresses are replaced wherever they occur.
    Shorter values found under a sensitive name (``password=hunter2``) are
    replaced only at the place they were found, so that "1" or "true" never
    changes unrelated text.
    """

    keys: dict[str, str] = field(default_factory=dict)  # value -> key
    # short values under sensitive names -> key
    positional: dict[str, str] = field(default_factory=dict)
    # raw "name=value" of a short query or form value -> (raw name, key)
    pairs: dict[str, tuple[str, str]] = field(default_factory=dict)
    # raw URL "user:password" -> (user key, password key or None)
    userinfo: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # set while rendering, so the file imports only what it uses
    needs_quote: bool = False
    needs_json: bool = False
    _compiled: tuple[re.Pattern[str], list[Callable[[], list[_Part]]]] | None = (
        field(default=None, init=False, repr=False)
    )

    def _all_keys(self) -> set[str]:
        used = set(self.keys.values()) | set(self.positional.values())
        for _, key in self.pairs.values():
            used.add(key)
        for user_key, password_key in self.userinfo.values():
            used.add(user_key)
            if password_key:
                used.add(password_key)
        return used

    def config_keys(self) -> list[str]:
        """Every config key the generated file reads, in a stable order."""
        ordered = list(self.keys.values()) + list(self.positional.values())
        for user_key, password_key in self.userinfo.values():
            ordered += [user_key] + ([password_key] if password_key else [])
        return list(dict.fromkeys(ordered))

    def _alloc(self, name: str) -> str:
        used = self._all_keys()
        base = _slug(name)
        key = base
        n = 2
        while key in used:
            key = f"{base}_{n}"
            n += 1
        return key

    def add(self, name: str, value: object) -> None:
        """Record a value found under a sensitive name, or an email address."""
        if not isinstance(value, str) or not value:
            return
        if value in self.keys:
            return
        if len(value) >= MIN_SECRET_LENGTH or EMAIL_RE.fullmatch(value):
            self.keys[value] = self._alloc(name)
        elif value not in self.positional:
            self.positional[value] = self._alloc(name)
        self._compiled = None

    def add_pair(self, name: str, raw_name: str, raw_value: str) -> None:
        """Record a query or form ``name=value`` as it is written in the text."""
        value = unquote_plus(raw_value)
        if len(value) >= MIN_SECRET_LENGTH or EMAIL_RE.fullmatch(value):
            self.add(name, value)
            return
        if not value:
            return
        needle = f"{raw_name}={raw_value}"
        if needle not in self.pairs:
            self.add(name, value)
            self.pairs[needle] = (raw_name, self.positional[value])
            self._compiled = None

    def add_userinfo(self, raw: str) -> None:
        """Record the ``user:password`` part of a URL; both are secrets."""
        if raw in self.userinfo:
            return
        user_key = self._alloc("url_user")
        # reserve the first key before choosing the second
        self.userinfo[raw] = (user_key, None)
        password_key = self._alloc("url_password") if ":" in raw else None
        self.userinfo[raw] = (user_key, password_key)
        self._compiled = None

    def _compile(
        self,
    ) -> tuple[re.Pattern[str], list[Callable[[], list[_Part]]]] | None:
        if self._compiled is not None:
            return self._compiled
        sources: list[str] = []
        handlers: list[Callable[[], list[_Part]]] = []
        for raw, (user_key, password_key) in self.userinfo.items():
            sources.append(r"(?<=//)" + re.escape(raw) + r"(?=@)")
            parts: list[_Part] = [_Ref(user_key, "quote")]
            if password_key:
                parts += [":", _Ref(password_key, "quote")]
            handlers.append(lambda parts=parts: parts)
        for needle, (raw_name, key) in self.pairs.items():
            sources.append(
                rf"(?<!{_VALUE_CHARS})" + re.escape(needle) + rf"(?!{_VALUE_CHARS})"
            )
            pair_parts: list[_Part] = [f"{raw_name}=", _Ref(key, "quote")]
            handlers.append(lambda parts=pair_parts: parts)
        forms: dict[str, tuple[str, bool]] = {}
        for value, key in self.keys.items():
            forms[value] = (key, False)
            encoded = quote(value, safe="")
            if encoded != value:
                forms.setdefault(encoded, (key, True))
        # longest first so a value is not split by a shorter one inside it
        for form in sorted(forms, key=len, reverse=True):
            key, encoded = forms[form]
            sources.append(re.escape(form))
            value_parts: list[_Part] = [_Ref(key, "quote" if encoded else "raw")]
            handlers.append(lambda parts=value_parts: parts)
        if not sources:
            return None
        pattern = re.compile(
            "|".join(f"(?P<g{i}>{src})" for i, src in enumerate(sources))
        )
        self._compiled = (pattern, handlers)
        return self._compiled

    def _scan(self, text: str) -> list[_Part]:
        compiled = self._compile()
        if compiled is None:
            return [text]
        pattern, handlers = compiled
        parts: list[_Part] = []
        pos = 0
        for match in pattern.finditer(text):
            if match.start() > pos:
                parts.append(text[pos : match.start()])
            parts += handlers[int(match.lastgroup[1:])]()  # type: ignore[index]
            pos = match.end()
        if pos < len(text):
            parts.append(text[pos:])
        return parts

    def _render(self, parts: Iterable[_Part]) -> str:
        pieces: list[str] = []
        literal = ""
        for part in parts:
            if isinstance(part, str):
                literal += part
                continue
            if literal:
                pieces.append(repr(literal))
                literal = ""
            if isinstance(part, _Code):
                pieces.append(part.code)
                continue
            lookup = f"_config(ctx, {part.key!r})"
            if part.mode == "quote":
                self.needs_quote = True
                lookup = f'quote({lookup}, safe="")'
            elif part.mode == "json":
                self.needs_json = True
                lookup = f"json.dumps({lookup})"
            pieces.append(lookup)
        if literal or not pieces:
            pieces.append(repr(literal))
        return " + ".join(pieces)

    def expression(self, text: str) -> str:
        """Python expression for ``text`` with each secret read from config."""
        return self._render(self._scan(text))

    def header_expression(self, name: str, value: str) -> str:
        """Like ``expression``, for a header, whose name tells what it holds."""
        if is_sensitive_name(name):
            key = self.keys.get(value) or self.positional.get(value)
            if key:
                return self._render([_Ref(key)])
        return self.expression(value)

    def body_expression(self, body: str, mime_type: str = "") -> str:
        """Python expression for a request body.

        A JSON body is rewritten string by string on its parsed values, so
        a secret holding quotes, backslashes or non-ASCII characters is found
        although the text spells it with escapes, and its replacement is
        written as a JSON string. Anything else is treated as text.
        """
        try:
            parsed = json.loads(body)
        except ValueError:
            return self._multipart_expression(body, mime_type)
        if not isinstance(parsed, (dict, list)):
            return self.expression(body)
        parts: list[_Part] = []
        pos = 0
        key = ""
        for match in _JSON_STRING.finditer(body):
            parts += self._scan(body[pos : match.start()])
            pos = match.end()
            decoded = json.loads(match.group())
            if _FOLLOWED_BY_COLON.match(body, match.end()):
                key = decoded  # a property name; its value comes next
                parts.append(match.group())
                continue
            parts += self._json_value(decoded, key, match.group())
        parts += self._scan(body[pos:])
        return self._render(parts)

    def _multipart_expression(self, body: str, mime_type: str) -> str:
        """A multipart body keeps its boundaries and headers as literal text;
        only the values of sensitive parts are read from config."""
        parts: list[_Part] = []
        pos = 0
        for start, end, name in _multipart_values(body, mime_type):
            secret = self.keys.get(body[start:end]) or self.positional.get(
                body[start:end]
            )
            if secret and is_sensitive_name(name, SENSITIVE_BODY_KEY_PARTS):
                parts += self._scan(body[pos:start])
                parts.append(_Ref(secret))
                pos = end
        parts += self._scan(body[pos:])
        return self._render(parts)

    def _json_value(self, decoded: str, key: str, raw: str) -> list[_Part]:
        if is_sensitive_name(key, SENSITIVE_BODY_KEY_PARTS):
            secret = self.keys.get(decoded) or self.positional.get(decoded)
            if secret:
                return [_Ref(secret, "json")]
        found = self._scan(decoded)
        if any(not isinstance(p, str) for p in found):
            self.needs_json = True
            return [_Code(f"json.dumps({self._render(found)})")]
        return [raw]

    def redact(self, text: str) -> str:
        """``text`` with each secret shown as ``<key>``, for comments and names."""
        return "".join(
            f"<{p.key}>" if isinstance(p, _Ref) else p
            for p in self._scan(text)
            if isinstance(p, (str, _Ref))
        )


_BOUNDARY_PARAM = re.compile(r'boundary="?([^";]+)"?', re.I)
_PART_NAME = re.compile(r'(?<![\w-])name="([^"]*)"', re.I)


def _multipart_values(body: str, mime_type: str) -> list[tuple[int, int, str]]:
    """Locate the parts of a multipart text body.

    The boundary comes from ``mime_type``; without one, the first line of the
    body (``--boundary``) gives it. Returns ``(start, end, name)`` for each
    part that has a ``name``, where ``body[start:end]`` is the part's value
    without the line break that precedes the next boundary. Anything that
    doesn't look like multipart gives an empty list.
    """
    found = _BOUNDARY_PARAM.search(mime_type)
    if found:
        boundary = found.group(1)
    elif body.startswith("--"):
        boundary = body.split("\n", 1)[0].rstrip("\r")[2:]
    else:
        return []
    delimiter = f"--{boundary}"
    if not boundary or delimiter not in body:
        return []
    values = []
    pos = body.find(delimiter)
    while pos != -1:
        start = pos + len(delimiter)
        if body.startswith("--", start):
            break  # the closing delimiter
        following = body.find(delimiter, start)
        end = len(body) if following == -1 else following
        head_end = -1
        for blank in ("\r\n\r\n", "\n\n"):
            at = body.find(blank, start, end)
            if at != -1 and (head_end == -1 or at < head_end):
                head_end, blank_len = at, len(blank)
        if head_end != -1:
            name = _PART_NAME.search(body, start, head_end)
            value_end = end
            for newline in ("\r\n", "\n"):
                if following != -1 and body.endswith(newline, head_end, end):
                    value_end = end - len(newline)
                    break
            if name:
                values.append((head_end + blank_len, value_end, name.group(1)))
        pos = following
    return values


def _collect_json_secrets(
    value: object, secrets: Secrets, key: str | None = None
) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _collect_json_secrets(v, secrets, k)
    elif isinstance(value, list):
        for v in value:
            _collect_json_secrets(v, secrets, key)
    elif (
        isinstance(value, str)
        and key
        and is_sensitive_name(key, SENSITIVE_BODY_KEY_PARTS)
    ):
        secrets.add(key, value)


def _collect_pairs(text: str, secrets: Secrets) -> None:
    """Record sensitive ``name=value`` pairs of a query or form string."""
    for raw_pair in text.split("&"):
        raw_name, equals, raw_value = raw_pair.partition("=")
        if not equals:
            continue
        name = unquote_plus(raw_name)
        if is_sensitive_name(name, SENSITIVE_BODY_KEY_PARTS):
            secrets.add_pair(name, raw_name, raw_value)


def _collect_multipart(body: str, mime_type: str, secrets: Secrets) -> bool:
    """Record sensitive parts of a multipart body; False if it isn't one."""
    values = _multipart_values(body, mime_type)
    for start, end, name in values:
        if is_sensitive_name(name, SENSITIVE_BODY_KEY_PARTS):
            secrets.add(name, body[start:end])
    return bool(values)


def collect_secrets(requests: Iterable[Request]) -> Secrets:
    """Find the values in the requests that must not appear in the output."""
    secrets = Secrets()
    for request in requests:
        for name, value in request.headers.items():
            if is_sensitive_name(name):
                secrets.add(name, value)
        parts = urlsplit(request.url)
        userinfo = parts.netloc.rpartition("@")[0]
        if userinfo:
            secrets.add_userinfo(userinfo)
        _collect_pairs(parts.query, secrets)
        if request.body is not None:
            try:
                _collect_json_secrets(json.loads(request.body), secrets)
            except ValueError:
                if not _collect_multipart(request.body, request.mime_type, secrets):
                    _collect_pairs(request.body, secrets)
        for text in [request.url, request.body or "", *request.headers.values()]:
            for email in EMAIL_RE.findall(text):
                secrets.add("email", email)
    return secrets


def _page_index(har: dict[str, Any]) -> dict[str, tuple[int, str]]:
    return {
        page["id"]: (n, page.get("title", page["id"]))
        for n, page in enumerate(har["log"].get("pages", []), start=1)
    }


def _host_report(entries: Iterable[dict[str, Any]]) -> tuple[Counter[str], int, str]:
    hosts: Counter[str] = Counter()
    static = 0
    for entry in entries:
        if is_static(entry):
            static += 1
        else:
            hosts[_netloc(entry["request"]["url"])] += 1
    lines = [f"  {n:5d}  {host}" for host, n in hosts.most_common()]
    return hosts, static, "\n".join(lines)


def _is_redirect(entry: dict[str, Any]) -> bool:
    # A recorded 304 depends on browser cache state; it carries no destination
    status = _status(entry)
    return 300 <= status < 400 and status != 304


def _redirect_target(entry: dict[str, Any]) -> str | None:
    """The absolute URL a redirect entry points to, if the HAR says."""
    response = entry["response"]
    target = response.get("redirectURL")
    if not target:
        for header in response.get("headers", []):
            if header["name"].lower() == "location":
                target = header["value"]
                break
    if not target:
        return None
    # Location may be relative to the request URL
    return urljoin(entry["request"]["url"], target)


class _EntryIndex:
    """Finds the entry that a redirect led to, without rescanning the HAR.

    A HAR doesn't say which entry was a redirect's hop. The rule never picks
    the wrong entry. If the destination URL occurs exactly once among the later
    entries, that entry is the hop. If it occurs zero or several times, the hop
    is unknown and the caller reports the redirect as not verified.
    """

    def __init__(self, entries: Sequence[dict[str, Any]]) -> None:
        self._by_url: dict[str, list[int]] = {}
        for i, entry in enumerate(entries):
            if _status(entry) > 0:
                url = urldefrag(entry["request"]["url"]).url
                self._by_url.setdefault(url, []).append(i)

    def hop_after(self, url: str, position: int) -> int | None:
        positions = self._by_url.get(urldefrag(url).url, [])
        later = positions[bisect_right(positions, position) :]
        return later[0] if len(later) == 1 else None


@dataclass
class _Chain:
    hops: list[int]  # entry positions, first request first
    # the first unlisted destination, or a note that the chain is too long
    blocked_host: str | None = None
    verified: bool = True


def _trace_redirects(
    entries: Sequence[dict[str, Any]],
    start: int,
    index: _EntryIndex,
    allowed: _HostMatcher,
) -> _Chain:
    """Follow the recorded redirects from ``entries[start]`` and check each hop.

    Every destination is host-checked from the URL the response names, so an
    unlisted host is caught even when the HAR can't tell which entry was the
    hop.
    """
    chain = _Chain(hops=[start])
    position = start
    while _is_redirect(entries[position]):
        target = _redirect_target(entries[position])
        if target is None:
            chain.verified = False
            break
        if not allowed(target):
            chain.blocked_host = _netloc(target)
            break
        # Past the cap the walk stops, so the converter can't say where the
        # chain ends, and it might reach an unlisted host. Browsers stop at 20
        # hops, so such chains are rare. The replay never follows them, and the
        # header lists them with the other redirects not followed.
        if len(chain.hops) > MAX_REDIRECT_HOPS:
            chain.blocked_host = f"(chain over {MAX_REDIRECT_HOPS} hops)"
            break
        following = index.hop_after(target, position)
        if following is None:
            # The host is fine but the HAR doesn't show, or doesn't show
            # unambiguously, where it goes next
            chain.verified = False
            break
        chain.hops.append(following)
        position = following
    return chain


def _cookie_names(entry: dict[str, Any]) -> list[str]:
    request = entry["request"]
    names = [c["name"] for c in request.get("cookies", [])]
    if not names:
        for header in request.get("headers", []):
            if header["name"].lower() == "cookie":
                names = [
                    pair.partition("=")[0].strip()
                    for pair in header["value"].split(";")
                    if pair.strip()
                ]
    return names


def _set_cookie_names(entry: dict[str, Any]) -> list[str]:
    response = entry["response"]
    names = [c["name"] for c in response.get("cookies", [])]
    if not names:
        names = [
            h["value"].partition("=")[0].strip()
            for h in response.get("headers", [])
            if h["name"].lower() == "set-cookie"
        ]
    return names


def select_requests(
    har: dict[str, Any],
    hosts: Iterable[str],
    include_static: bool = False,
    source_name: str = "HAR",
) -> Journey:
    """Pick the entries to replay and report what was dropped or changed.

    Entries are walked once in recorded order. Aborted entries (status 0 or
    less) are skipped. A redirect chain is checked hop by hop, and the replay
    handles it in one of three ways:

    - a hop leads to an unlisted host: the first request is kept, does not
      follow the redirect, and expects the recorded 3xx;
    - every hop is listed and present: the chain collapses into the first
      request, which follows it and expects the final status;
    - the next hop can't be traced: the request follows the redirect and the
      redirect is reported as not verified.

    Args:
        har: the parsed HAR.
        hosts: glob patterns of the hosts to keep.
        include_static: keep page assets and CORS preflights.
        source_name: name shown in reports.

    Returns:
        The selected requests and what was left out.
    """
    entries = sorted(har["log"]["entries"], key=_started_at)
    pages = _page_index(har)
    allowed = _HostMatcher(hosts)
    index = _EntryIndex(entries)
    journey = Journey(source_name=source_name)
    consumed: set[int] = set()
    # Only responses the replay receives count as setting a cookie. A response
    # from a dropped host or a static asset never reaches the journey's cookie
    # jar, so a later request that needs it is reported too. This is stricter
    # than "no earlier Set-Cookie in the HAR" on purpose.
    set_names: set[str] = set()

    for position, entry in enumerate(entries):
        if position in consumed or _status(entry) <= 0:
            continue
        request = entry["request"]
        if not include_static and is_static(entry):
            journey.dropped_static += 1
            continue
        if not allowed(request["url"]):
            journey.dropped_hosts[_netloc(request["url"])] += 1
            continue
        method = request["method"].lower()
        if method not in SUPPORTED_METHODS:
            logger.warning(
                "Skipping unsupported method %s %s",
                _clean(method.upper()),
                _clean(request["url"]),
            )
            continue

        replayed = [position]

        status = _status(entry)
        follow = True
        expected: str
        if _is_redirect(entry):
            chain = _trace_redirects(entries, position, index, allowed)
            # Later hops are part of this request's replay, so they are not
            # emitted again on their own
            consumed.update(chain.hops[1:])
            if chain.blocked_host is None:
                replayed = chain.hops
            recorded = Redirect(method.upper(), request["url"], status)
            if chain.blocked_host is not None:
                follow = False
                expected = repr(status)
                recorded.host = chain.blocked_host
                journey.not_followed.append(recorded)
            elif chain.verified:
                expected = _final_status(_status(entries[chain.hops[-1]]))
            else:
                expected = UNVERIFIED_EXPECTED_STATUS
                journey.not_verified.append(recorded)
        else:
            expected = _final_status(status)

        # Every hop of a followed chain is replayed with its own cookies, so
        # each is checked against what the responses before it set
        for hop in replayed:
            for name in _cookie_names(entries[hop]):
                if name not in set_names and name not in journey.initial_cookies:
                    journey.initial_cookies.append(name)
            set_names.update(_set_cookie_names(entries[hop]))
        post_data = request.get("postData")
        page_no, page_title = pages.get(entry.get("pageref"), (0, ""))
        journey.requests.append(
            Request(
                entry=entry,
                method=method,
                url=request["url"],
                headers=set_request_headers_dict(entry),
                body=post_data.get("text") if post_data else None,
                mime_type=(post_data or {}).get("mimeType") or "",
                expected_status=expected,
                follow_redirects=follow,
                page_no=page_no,
                page_title=page_title,
            )
        )

    if journey.requests:
        journey.gaps_s = _recorded_gaps(journey.requests)
    return journey


def _final_status(status: int) -> str:
    # a recorded 304 depends on browser cache state; a replay may get 200
    return "[200, 304]" if status == 304 else repr(status)


def _recorded_gaps(requests: Sequence[Request]) -> list[float]:
    """Seconds from each request's start to the next one's; 0 for the last."""
    gaps = []
    for current, following in zip(requests, requests[1:]):
        gap = _started_at(following.entry) - _started_at(current.entry)
        gaps.append(round(max(gap.total_seconds(), 0.0), 3))
    return [*gaps, 0.0]


def _transaction_name(request: Request, secrets: Secrets) -> str:
    parts = urlsplit(request.url)
    # no query string, so repeated calls aggregate under one name, and no
    # user:password@, which is a credential
    target = f"{request.method.upper()} {_netloc(request.url)}{parts.path or '/'}"
    if request.page_no:
        target = f"Page {request.page_no} | {target}"
    return secrets.redact(target)


def _render_headers(headers: dict[str, str], secrets: Secrets) -> str:
    if not headers:
        return "{}"
    lines = "".join(
        f"                    {name!r}: {secrets.header_expression(name, value)},\n"
        for name, value in headers.items()
    )
    return "{\n" + lines + "                }"


def _render_request(request: Request, index: int, n: int, secrets: Secrets) -> str:
    body = ""
    if request.body is not None:
        body = f"                data={secrets.body_expression(request.body, request.mime_type)},\n"
    redirects = ""
    if not request.follow_redirects:
        redirects = "                allow_redirects=False,\n"
    return TEMPLATE.render(
        name=repr(_transaction_name(request, secrets)),
        method=request.method,
        url=secrets.expression(request.url),
        headers=_render_headers(request.headers, secrets),
        body=body,
        redirects=redirects,
        expected_status=request.expected_status,
        separation=f"SEPARATION_S or RECORDED_GAPS_S_c{n}[{index}]",
    )


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _comment_block(lines: Iterable[str]) -> str:
    # every line is cleaned here, so no header value can end its comment
    return "".join(f"# {_clean(line)}".rstrip() + "\n" for line in lines)


def _header_lines(journeys: Sequence[Journey], secrets: Secrets) -> list[str]:
    names = ", ".join(j.source_name for j in journeys)
    kept: Counter[str] = Counter()
    dropped: Counter[str] = Counter()
    for journey in journeys:
        kept.update(_netloc(r.url) for r in journey.requests)
        dropped.update(journey.dropped_hosts)
    static = sum(j.dropped_static for j in journeys)

    header = [
        f"Generated by `mite convert` from {names}.",
        "",
        # Redaction is best effort by design. The converter can't catch a
        # secret in a field or format it doesn't know, so the file says so first.
        "Redaction is best effort: it only works on known field names and",
        "formats. This file is a starting point to review and edit. Check it",
        "for credentials before you share or commit it.",
        "",
        f"Kept {_plural(sum(kept.values()), 'request')} to:",
        *[f"  {host} ({n})" for host, n in kept.most_common()],
    ]
    if static:
        header.append(
            f"Dropped {static} static assets and CORS preflights"
            " (--include-static keeps them)."
        )
    if dropped:
        header.append(
            f"Dropped {_plural(sum(dropped.values()), 'request')}"
            " to hosts not in --allow-host:"
        )
        header += [f"  {host} ({n})" for host, n in dropped.most_common()]

    not_followed = [r for j in journeys for r in j.not_followed]
    if not_followed:
        header += [
            "",
            "Redirects not followed, because the destination host is not in",
            "--allow-host or the chain is too long to check. These requests",
            "expect the recorded redirect status; add the host to --allow-host",
            "to follow them:",
        ]
        header += [
            secrets.redact(f"  {r.method} {r.url} -> {r.host} ({r.status})")
            for r in not_followed
        ]
    not_verified = [r for j in journeys for r in j.not_verified]
    if not_verified:
        header += [
            "",
            "Redirect not verified: the recording doesn't show, or doesn't show",
            "unambiguously, where these lead next, so the replay follows them",
            "and could reach a host you did not choose:",
        ]
        header += [
            secrets.redact(f"  {r.method} {r.url} ({r.status})") for r in not_verified
        ]
    for journey in journeys:
        if journey.initial_cookies:
            header += [
                "",
                f"{journey.source_name} sent cookies that no earlier response",
                "set, so they came from before the recording and are not replayed:",
                "  " + ", ".join(journey.initial_cookies),
                "If the journey needs them, record from a fresh browser session.",
            ]
    header.append("")
    config_keys = secrets.config_keys()
    if config_keys:
        header += [
            "Values that looked like credentials or personal data were removed",
            "from the recording. Set them before running:",
            *[f"  export MITE_CONF_{key}=..." for key in config_keys],
            "Tokens the application issues during the journey, for example at",
            "login, must be set the same way for now.",
            "",
        ]
    header += [
        "Run a journey once:",
        "  mite journey <module>:journey_c0 --runs=1",
        "Run all of them under load (edit TARGET_TPS_cN and DURATION_S below):",
        "  mite scenario <module>:scenario",
        "<module> is this file's name without .py; run from its directory.",
    ]
    return header


def _render_constants(journeys: Sequence[Journey]) -> str:
    out = (
        "# Load settings: edit these to change the test.\n"
        "# The minimum seconds each request lasts. 0 uses the gaps between\n"
        "# requests as recorded (RECORDED_GAPS_S_cN).\n"
        "SEPARATION_S = 1\n"
        "DURATION_S = 300\n"
        "\n"
    )
    for n, journey in enumerate(journeys):
        out += (
            f"# Requests per second across all running copies of journey_c{n}.\n"
            f"TARGET_TPS_c{n} = 1  # default; edit to change the rate\n"
            f"# Seconds from each request of journey_c{n} to the next, as recorded.\n"
            f"RECORDED_GAPS_S_c{n} = {journey.gaps_s!r}\n"
            "\n"
        )
    return out


SCENARIO_HELPERS = '''\
def _journeys_running(target_tps, gaps):
    """Journeys to run at once so all of them make about ``target_tps``.

    One journey makes len(gaps) requests in at least SEPARATION_S seconds
    each, or the recorded gaps when SEPARATION_S is 0. Both are read when this
    runs, so editing the constants above needs no regeneration.
    """
    requests = len(gaps)
    seconds = SEPARATION_S * requests if SEPARATION_S else sum(gaps)
    if not seconds:
        # no separation to size a journey by; run one at a time
        return 1
    return max(1, math.ceil(target_tps * seconds / requests))
'''


def _render_file(journeys: Sequence[Journey], secrets: Secrets) -> str:
    # Render the journeys first, because rendering decides which imports are
    # needed
    body = ""
    for n, journey in enumerate(journeys):
        body += f"@mite_http\nasync def journey_c{n}(ctx):\n"
        page_no = None
        for i, request in enumerate(journey.requests):
            if request.page_no != page_no:
                page_no = request.page_no
                if page_no:
                    title = _clean(secrets.redact(request.page_title))
                    body += f"    # Page {page_no}: {title}\n"
                else:
                    body += "    # Requests not linked to a page\n"
            body += _render_request(request, i, n, secrets)
        body = body.rstrip("\n") + "\n\n\n"
    body += "def scenario():\n    return [\n"
    for n in range(len(journeys)):
        body += (
            "        [\n"
            f'            f"{{__name__}}:journey_c{n}",\n'
            "            None,\n"
            "            Constant(\n"
            "                duration=DURATION_S,\n"
            f"                tps=_journeys_running(TARGET_TPS_c{n}, RECORDED_GAPS_S_c{n}),\n"
            "            ),\n"
            "        ],\n"
        )
    body += "    ]\n"

    stdlib = ["import json"] if secrets.needs_json else []
    stdlib.append("import math")
    if secrets.needs_quote:
        stdlib.append("from urllib.parse import quote")
    mite_imports = [
        "from mite import ensure_fixed_separation",
        "from mite.volume_model import Constant",
        "from mite_http import mite_http",
        "from mite_http.checks import check_status_code",
    ]
    config_keys = secrets.config_keys()
    if config_keys:
        mite_imports.insert(1, "from mite.exceptions import MiteError")

    out = _comment_block(_header_lines(journeys, secrets)) + "\n"
    out += "\n".join(stdlib + [""] + mite_imports) + "\n\n\n"
    out += _render_constants(journeys) + "\n"
    out += SCENARIO_HELPERS + "\n\n"
    if config_keys:
        out += (
            "def _config(ctx, key):\n"
            "    value = ctx.config.get(key)\n"
            "    if value is None:\n"
            '        raise MiteError(f"Missing config {key!r}: set MITE_CONF_{key}")\n'
            "    return value\n"
            "\n\n"
        )
    return out + body


def _load(path: str | os.PathLike[str]) -> dict[str, Any]:
    with open(path, "r") as f:
        return json.load(f)


def _write_new(path: str | os.PathLike[str], text: str) -> None:
    """Create ``path`` with ``text``, mode 0600, and never overwrite.

    ``O_EXCL`` refuses an existing file. The write is not atomic, but a
    failed write removes the partial file, so a retry isn't blocked by it.
    The mode is 0600 because the file can hold hostnames and request shapes
    from a private system. The plan gives this to the command in Phase 3; it
    lives here so the command can reuse it.
    """
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise HarConversionError(
            f"{path} already exists; refusing to overwrite"
        ) from None
    except OSError as error:
        raise HarConversionError(
            f"could not write {path}: {error.strerror or error}; nothing was written"
        ) from error
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as error:
        Path(path).unlink(missing_ok=True)
        raise HarConversionError(
            f"could not write {path}: {error.strerror or error}; nothing was written"
        ) from error


def har_convert_to_mite(
    file_names: str | os.PathLike[str] | Sequence[str | os.PathLike[str]],
    converted_file_name: str | os.PathLike[str],
    hosts: Sequence[str] | None = None,
    include_static: bool = False,
) -> Conversion:
    """Convert HAR files to a file of ``mite_http`` journeys and a scenario.

    Each HAR becomes one journey, ``journey_c0``, ``journey_c1`` and so on,
    with its own ``TARGET_TPS_cN`` and ``RECORDED_GAPS_S_cN`` constants.
    The shared ``SEPARATION_S`` sets the minimum time each request lasts;
    0 uses the recorded gaps. Nothing is written when the conversion fails.

    Args:
        file_names: a HAR path, or several, one journey each.
        converted_file_name: the file to create. It must not exist; it is
            written with mode 0600.
        hosts: glob patterns of the hosts to keep, such as
            ``*.example.com``. Without them nothing is written and the error
            lists the hosts in the recording.
        include_static: keep page assets and CORS preflights.

    Returns:
        The journeys that were written.

    Raises:
        HarConversionError: no hosts given, no request matched, or the
            destination exists.
    """
    if isinstance(file_names, (str, os.PathLike)):
        file_names = [file_names]
    paths = [Path(name) for name in file_names]
    hars = [_load(path) for path in paths]
    names = ", ".join(path.name for path in paths)

    if not hosts:
        seen: Counter[str] = Counter()
        static = 0
        for har in hars:
            counts, n_static, _ = _host_report(har["log"]["entries"])
            seen.update(counts)
            static += n_static
        report = "\n".join(f"  {n:5d}  {host}" for host, n in seen.most_common())
        top = seen.most_common(1)[0][0] if seen else "HOST"
        raise HarConversionError(
            "no --allow-host given; nothing was written\n\n"
            f"Hosts in {names} (request counts, {static} static assets not"
            f" counted):\n{report}\n\n"
            "Choose the hosts you want to test, for example: "
            f"mite convert --allow-host={top} {paths[0]} {converted_file_name}"
        )

    journeys = [
        select_requests(har, hosts, include_static, source_name=path.name)
        for har, path in zip(hars, paths)
    ]
    # A HAR with nothing kept would give an empty journey; skip it, and fail
    # only if no HAR gave anything
    journeys = [j for j in journeys if j.requests]
    if not journeys:
        raise HarConversionError(
            f"no requests in {names} match --allow-host={','.join(hosts)};"
            " nothing was written"
        )
    secrets = collect_secrets([r for j in journeys for r in j.requests])
    _write_new(converted_file_name, _render_file(journeys, secrets))
    return Conversion(journeys)
