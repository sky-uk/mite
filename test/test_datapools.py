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
