import pytest
from pytest import raises

from mite.datapools import (
    RECYCLABLE_EMPTIED_MESSAGE,
    DataPool,
    DataPoolExhausted,
    DataPoolItem,
    UnexpectedDataPoolExhausted,
    IterableDataPool,
    RecyclableIterableDataPool,
)
from mite.scenario import ScenarioManager
from mite.test import run_single_journey


@pytest.mark.asyncio
class TestRecyclableIterableDataPool:
    async def test_recycling(self):
        scenario_manager = ScenarioManager()
        iterable = "abcdefgh"
        dp = RecyclableIterableDataPool(iterable)
        for _ in range(len(iterable) * 20):
            dpi = await dp.checkout(scenario_manager)
            await dp.checkin(dpi.id)
        assert (await dp.checkout(scenario_manager)).data == "a"

    async def test_raises_when_exhausted(self):
        scenario_manager = ScenarioManager()
        iterable = "ab"
        dp = RecyclableIterableDataPool(iterable)
        await dp.checkout(scenario_manager)
        await dp.checkout(scenario_manager)
        with raises(Exception, match="Recyclable iterable datapool was emptied!"):
            await dp.checkout(scenario_manager)

    async def test_unexpected_exhaustion_does_not_remove_scenario(self):
        scenario_manager = ScenarioManager()
        dp = RecyclableIterableDataPool("ab")
        await dp.checkout(scenario_manager)
        await dp.checkout(scenario_manager)

        with raises(UnexpectedDataPoolExhausted) as excinfo:
            await dp.checkout(scenario_manager)

        assert str(excinfo.value) == RECYCLABLE_EMPTIED_MESSAGE
        assert not isinstance(excinfo.value, DataPoolExhausted)

    async def test_checkin(self):
        scenario_manager = ScenarioManager()
        iterable = "ab"
        dp = RecyclableIterableDataPool(iterable)
        xa = await dp.checkout(scenario_manager)
        await dp.checkout(scenario_manager)
        await dp.checkin(xa.id)
        x = await dp.checkout(scenario_manager)
        assert x.data == "a"

    async def test_does_not_consume_until_checkout_called(self):
        def my_iterable():
            raise Exception("oops")
            yield None

        scenario_manager = ScenarioManager()
        dp = RecyclableIterableDataPool(my_iterable())
        with raises(Exception, match="oops"):
            await dp.checkout(scenario_manager)


@pytest.mark.asyncio
class TestIterableDataPool:
    async def test_raises_when_exhausted(self):
        scenario_manager = ScenarioManager()
        iterable = "abcdefgh"
        dp = IterableDataPool(iterable)
        for _ in range(len(iterable)):
            dpi = await dp.checkout(scenario_manager)
            await dp.checkin(dpi.id)
        with raises(DataPoolExhausted):
            await dp.checkout(scenario_manager)

    async def test_does_not_consume_until_checkout_called(self):
        def my_iterable():
            raise Exception("oops")
            yield None

        scenario_manager = ScenarioManager()
        dp = IterableDataPool(my_iterable())
        with raises(Exception, match="oops"):
            await dp.checkout(scenario_manager)


class TestLimitedDataPool:
    async def test_without_a_datapool_hands_out_empty_items(self):
        from mite.datapools import DataPoolExhausted, LimitedDataPool

        pool = LimitedDataPool(2)
        items = [await pool.checkout(None), await pool.checkout(None)]
        assert [item.data for item in items] == [(), ()]
        assert items[0].id != items[1].id
        with pytest.raises(DataPoolExhausted):
            await pool.checkout(None)

    async def test_with_a_datapool_hands_out_its_items_then_is_exhausted(self):
        from mite.datapools import DataPoolExhausted, IterableDataPool, LimitedDataPool

        pool = LimitedDataPool(2, IterableDataPool([("a",), ("b",), ("c",)]))
        assert [(await pool.checkout(None)).data for _ in range(2)] == [("a",), ("b",)]
        with pytest.raises(DataPoolExhausted):
            await pool.checkout(None)

    async def test_the_datapool_running_out_first_ends_it_too(self):
        from mite.datapools import DataPoolExhausted, IterableDataPool, LimitedDataPool

        pool = LimitedDataPool(5, IterableDataPool([("a",)]))
        await pool.checkout(None)
        with pytest.raises(DataPoolExhausted):
            await pool.checkout(None)

    async def test_passes_check_ins_on(self):
        from unittest.mock import AsyncMock

        from mite.datapools import DataPoolItem, LimitedDataPool

        inner = AsyncMock()
        inner.checkout.return_value = DataPoolItem(9, ("x",))
        pool = LimitedDataPool(1, inner)
        item = await pool.checkout(None)
        await pool.checkin(item.id)
        inner.checkin.assert_awaited_once_with(9)

    async def test_an_item_not_ready_yet_doesnt_count(self):
        from unittest.mock import AsyncMock

        from mite.datapools import DataPoolItem, LimitedDataPool

        inner = AsyncMock()
        inner.checkout.side_effect = [None, DataPoolItem(1, ())]
        pool = LimitedDataPool(1, inner)
        assert await pool.checkout(None) is None
        assert (await pool.checkout(None)).id == 1

class _OnlyCheckout(DataPool):
    async def checkout(self, config):
        return DataPoolItem(1, "x")


class _OnlyCheckin(DataPool):
    async def checkin(self, item_id):
        pass


@pytest.mark.parametrize(
    "cls, missing",
    [
        pytest.param(DataPool, "checkin", id="no_methods"),
        pytest.param(_OnlyCheckout, "checkin", id="only_checkout"),
        pytest.param(_OnlyCheckin, "checkout", id="only_checkin"),
    ],
)
def test_datapool_subclass_missing_abstract_method_cannot_be_instantiated(
    cls, missing
):
    with raises(TypeError, match=missing):
        cls()


@pytest.mark.asyncio
async def test_run_single_journey_with_core_datapool():
    seen = []

    async def journey(ctx, a, b):
        seen.append((a, b))

    result = await run_single_journey({}, journey, IterableDataPool([("x", "y")]))
    assert seen == [("x", "y")]
    assert "messages" in result
