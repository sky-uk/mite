import logging
from abc import ABC, abstractmethod
from collections import deque, namedtuple
from itertools import count

logger = logging.getLogger(__name__)


DataPoolItem = namedtuple("DataPoolItem", "id data".split())


class DataPoolExhausted(BaseException):
    pass


class UnexpectedDataPoolExhausted(Exception):
    """Raised by a recyclable datapool when every item is checked out.

    This means the datapool has fewer items than journeys running at
    once. Mite does not catch it, so the run fails. It does not subclass
    `DataPoolExhausted`, which would silently remove the scenario.
    """


RECYCLABLE_EMPTIED_MESSAGE = (
    "Recyclable iterable datapool was emptied! Every item is checked out, "
    "so use a datapool with at least as many items as journeys running at once."
)


class DataPool(ABC):
    """Base class for datapools.

    A datapool supplies one item of test data each time a journey
    starts. Subclass it and fill in `checkout` and `checkin`.

    Mite calls `checkout` with the keyword `config=`, so keep that
    parameter name. The `data` of the returned `DataPoolItem` must be a
    tuple, because Mite unpacks it into the journey's arguments.
    Raising `DataPoolExhausted` from `checkout` ends the scenario. A
    recyclable datapool that runs out should raise
    `UnexpectedDataPoolExhausted` instead, so the run fails.

    Mite calls `checkin` with the item's id when the journey that used
    the item has finished. Mite skips the call if the scenario is no
    longer registered with the scenario manager.

    Inheriting from this class is optional. Mite does not check the
    type of a datapool, so any object with these two async methods
    works.
    """

    @abstractmethod
    async def checkout(self, config) -> DataPoolItem:
        """Return the next `DataPoolItem`, or raise `DataPoolExhausted`."""

    @abstractmethod
    async def checkin(self, item_id):
        """Take back the item with this id."""


class RecyclableIterableDataPool(DataPool):
    def __init__(self, iterable):
        self._data = iterable
        self._initialized = False
        self._available = None

    def _initialize_once(self):
        if self._initialized:
            return
        self._data = tuple(self._data)
        self._available = deque(range(len(self._data)))
        self._initialized = True

    async def checkout(self, config):
        self._initialize_once()
        if self._available:
            item_id = self._available.popleft()
            return DataPoolItem(item_id, self._data[item_id])
        else:
            raise UnexpectedDataPoolExhausted(RECYCLABLE_EMPTIED_MESSAGE)

    async def checkin(self, item_id):
        if self._available is None:
            logger.error(
                f"{repr(self)}: checkin called for {item_id} before the datapool "
                "was initialized!  Maybe a stale runner is hanging around"
            )
            return
        self._available.append(item_id)


class IterableDataPool(DataPool):
    def __init__(self, iterable):
        self._iter = enumerate(iterable, 1)

    async def checkout(self, config):
        try:
            item_id, data = next(self._iter)
        except StopIteration as e:
            raise DataPoolExhausted() from e
        return DataPoolItem(item_id, data)

    async def checkin(self, item_id):
        pass


def iterable_datapool(fn):
    return IterableDataPool(fn())


def recyclable_iterable_datapool(fn):
    return RecyclableIterableDataPool(fn())


class SingleRunDataPool(DataPool):
    def __init__(self, data_item):
        self.has_ran = False
        self.data_item = data_item

    async def checkin(self, item_id):
        pass

    async def checkout(self, config):
        if not self.has_ran:
            self.has_ran = True
            return DataPoolItem(1, (self.data_item,))
        raise DataPoolExhausted()


class LimitedDataPool(DataPool):
    """A datapool that hands out at most `runs` items, then is exhausted,
    which ends the scenario: from `data_pool`, or without one, items with
    no data (so the journey is called with no arguments). Check-ins are
    passed on, so a pool that hands items out again still can."""

    def __init__(self, runs, data_pool=None):
        self._remaining = runs
        self._data_pool = data_pool
        self._ids = count(1)

    async def checkout(self, config):
        if self._remaining <= 0:
            raise DataPoolExhausted()
        if self._data_pool is None:
            item = DataPoolItem(next(self._ids), ())
        else:
            item = await self._data_pool.checkout(config)
            if item is None:
                return None
        self._remaining -= 1
        return item

    async def checkin(self, item_id):
        if self._data_pool is not None:
            await self._data_pool.checkin(item_id)
