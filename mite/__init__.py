"""
.. module:: mite
   :synopsis: Functions for use with Mite

"""


import contextlib
import random
import time

from importlib.metadata import distribution, PackageNotFoundError

import mite.utils

from .context import Context
from .exceptions import MiteError  # noqa: F401

with contextlib.suppress(PackageNotFoundError):
    __version__ = distribution(__name__).version


# TODO: move to test.py?
def test_context(extensions=("http",), **config):
    runner_config = {}
    runner_config.update(config.items())
    return Context(print, runner_config)


class ensure_separation_from_callable:
    def __init__(self, sep_callable, loop=None):
        self._sep_callable = sep_callable

    async def __aenter__(self):
        self._start = time.time()

    def _sleep_time(self):
        return self._sep_callable() - (time.time() - self._start)

    async def __aexit__(self, *args):
        sleep_time = self._sleep_time()
        if sleep_time > 0:
            await mite.utils.sleep(sleep_time)


def ensure_fixed_separation(separation):
    """Pad the time a block takes so that it lasts at least ``separation`` seconds.

    The sleep runs when the block exits and covers whatever time is left. If the
    block already took longer, there is no pause.

    Args:
        separation: integer or float minimum number of seconds the block
            lasts, counted from entering it

    Example usage:
    >>> async with ensure_fixed_separation(5):
    ...     await do_something()
    """

    def fixed_separation():
        return separation

    return ensure_separation_from_callable(fixed_separation)


def ensure_average_separation(mean_separation, plus_minus=None):
    """Pad the time a block takes so that it lasts at least a randomised target.

    Each use picks a target of ``mean_separation`` plus or minus a random amount.
    The sleep runs when the block exits and covers whatever time is left. If the
    block already took longer, there is no pause.

    Args:
        mean_separation: integer or float average minimum number of seconds a
            block lasts, counted from entering it

    Kwargs:
        plus_minus: integer or float maximum variation of the target, defaults
            to a quarter of ``mean_separation``

    Example usage:
    >>> async with ensure_average_separation(5):
    ...     await do_something()
    """
    if plus_minus is None:
        plus_minus = mean_separation * 0.25

    def average_separation():
        return mean_separation + (random.random() * plus_minus * 2) - plus_minus

    return ensure_separation_from_callable(average_separation)
