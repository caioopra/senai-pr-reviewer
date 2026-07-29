"""Fixtures compartilhadas da suite do app (sistema sob teste). Ver README,
secao 'tests/ vs tests_app/': isto testa o acme/orders-api, nao o agente."""

from datetime import datetime

import pytest

from app.orders import Order


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0)


@pytest.fixture
def make_order(now):
    def _make(**overrides):
        defaults = dict(id="ORD-1", customer_id="cust-1", created_at=now, amount_cents=10_000)
        defaults.update(overrides)
        return Order(**defaults)

    return _make
