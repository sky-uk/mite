"""Processors: what ``mite receiver`` and the test commands pass messages to.

A processor is any object with a ``process_message(message)`` method, given
each message as a dict, and/or a ``process_raw_message(raw)`` method, given
each message as msgpack bytes. If it has a ``close()`` method, that's called
when the command stops.

``--processor`` names a class or factory that makes one, as a Python call
with literal arguments::

    mite.processors.collector:Collector
    mite.processors.collector:Collector("collector_data", roll_after=100000, use_json=True)

Without parentheses it's called with no arguments. The arguments are parsed,
not evaluated: only literals (strings, numbers, booleans, None, and lists,
tuples, dicts and sets of them) are allowed.
"""

import ast
import logging
import re

from ..utils import spec_import

logger = logging.getLogger(__name__)

_SPEC = re.compile(r"^\s*([\w.]+:[\w.]+)\s*(\(.*\))?\s*$", re.DOTALL)


class ProcessorError(ValueError):
    pass


def parse_processor(text):
    """(spec, args, kwargs) from "module:attribute(arg, key=value)"."""
    match = _SPEC.match(text)
    if not match:
        raise ProcessorError(
            f"--processor {text!r}: expected module:attribute, optionally with arguments, "
            'e.g. mite.processors.collector:Collector(target_dir="collector_data")'
        )
    spec, call = match.groups()
    if call is None:
        return spec, (), {}
    try:
        node = ast.parse(f"f{call}", mode="eval").body
    except SyntaxError as e:
        raise ProcessorError(f"--processor {text!r}: the arguments aren't valid: {e.msg}") from None
    if not isinstance(node, ast.Call) or any(isinstance(a, ast.Starred) for a in node.args) or any(
        k.arg is None for k in node.keywords
    ):
        raise ProcessorError(f"--processor {text!r}: the arguments aren't valid")
    try:
        args = tuple(ast.literal_eval(a) for a in node.args)
        kwargs = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
    except ValueError:
        raise ProcessorError(
            f"--processor {text!r}: arguments must be literals (strings, numbers, True, False, None, "
            "or lists, tuples, dicts and sets of them)"
        ) from None
    return spec, args, kwargs


def processor_factory(text):
    """(factory, args, kwargs): the class or factory `text` names, and the
    arguments to call it with."""
    spec, args, kwargs = parse_processor(text)
    try:
        factory = spec_import(spec)
    except (ImportError, AttributeError) as e:
        raise ProcessorError(f"--processor {text!r}: can't import {spec}: {e}") from None
    return factory, args, kwargs


def make_processor(text, factory, args, kwargs):
    """Call `factory` and check the result is a processor."""
    try:
        processor = factory(*args, **kwargs)
    except TypeError as e:
        raise ProcessorError(f"--processor {text!r}: {e}") from None
    if not (callable(getattr(processor, "process_message", None)) or callable(getattr(processor, "process_raw_message", None))):
        raise ProcessorError(f"--processor {text!r}: it has neither a process_message nor a process_raw_message method")
    return processor


def load_processor(text):
    """The processor that `text` names and configures."""
    return make_processor(text, *processor_factory(text))


def add_processor(receiver, processor):
    """Pass `receiver`'s messages to `processor`, by whichever of its methods
    it has."""
    if callable(getattr(processor, "process_message", None)):
        receiver.add_listener(processor.process_message)
    if callable(getattr(processor, "process_raw_message", None)):
        receiver.add_raw_listener(processor.process_raw_message)


def close_processors(processors):
    for processor in processors:
        close = getattr(processor, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.exception(f"Error closing processor {processor!r}")
