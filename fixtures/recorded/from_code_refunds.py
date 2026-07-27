"""Suite gravada (--recorded) do gerador ingenuo (from_code) para app/refunds.py.
Contraexemplo pedagogico: gerado so a partir do codigo, sem conhecer a regra
de negocio, entao nao cobre o caso de arredondamento de meio centavo."""

from datetime import datetime

from app.orders import Order
from app.refunds import calculate_refund, refund_order
from app.payments import PaymentProvider


def test_calculate_refund_returns_int():
    order = Order(id="1", customer_id="c1", created_at=datetime.now(), amount_cents=10000)
    result = calculate_refund(order)
    assert isinstance(result, int)


def test_calculate_refund_round_value():
    order = Order(id="2", customer_id="c1", created_at=datetime.now(), amount_cents=10000)
    assert calculate_refund(order) == 9800


def test_calculate_refund_another_round_value():
    order = Order(id="3", customer_id="c1", created_at=datetime.now(), amount_cents=15000)
    assert calculate_refund(order) == 14700


def test_refund_order_calls_provider():
    order = Order(id="4", customer_id="c1", created_at=datetime.now(), amount_cents=10000)
    provider = PaymentProvider()
    provider.refund = lambda order_id, amount_cents: {"status": "ok"}
    refund_order(order, "c1", datetime.now(), provider)
    assert order.status == "reembolsado"
