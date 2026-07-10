"""Order lifecycle store."""

import pytest
from persistence.database import Database
from services.accounting.lifecycle import OrderLifecycleStore


@pytest.fixture
async def store(tmp_path):
    db = Database(str(tmp_path / "lc.db"))
    await db.initialize()
    s = OrderLifecycleStore(db)
    await s.ensure_schema()
    yield s
    await db.close()


class TestLifecycle:
    async def test_upsert_and_get(self, store):
        await store.upsert(
            client_order_id='cli-1',
            pair='BTC/USD',
            side='buy',
            state='SUBMITTED',
            quantity=0.01,
            venue_order_id='ord-9',
        )
        row = await store.get('cli-1')
        assert row is not None
        assert row['state'] == 'SUBMITTED'
        assert row['venue_order_id'] == 'ord-9'

        await store.upsert(
            client_order_id='cli-1',
            pair='BTC/USD',
            side='buy',
            state='FILLED',
            filled_qty=0.01,
        )
        row2 = await store.get('cli-1')
        assert row2['state'] == 'FILLED'
        assert float(row2['filled_qty']) == pytest.approx(0.01)

    async def test_invalid_state(self, store):
        with pytest.raises(ValueError):
            await store.upsert(
                client_order_id='x', pair='A/B', side='buy', state='NOPE',
            )
