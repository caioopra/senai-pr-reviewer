"""Prova que os bugs plantados existem: app/ (com bug) diverge de
variants/fixed/ (corrigido) exatamente nos casos de fronteira, e concorda em
todos os outros. Isso garante que a Demo 2 tem o que mostrar."""

from datetime import datetime, timedelta

from app.orders import Order, can_cancel
from app.refunds import calculate_refund
from variants.fixed.orders import can_cancel as can_cancel_fixed
from variants.fixed.refunds import calculate_refund as calculate_refund_fixed

CRIADO_EM = datetime(2026, 1, 1, 10, 0, 0)


def _pedido(amount_cents: int) -> Order:
    return Order(id="o1", customer_id="c1", created_at=CRIADO_EM, amount_cents=amount_cents)


def test_cancelamento_diverge_exatamente_as_24_horas():
    pedido = _pedido(10000)
    limite = CRIADO_EM + timedelta(hours=24)

    assert can_cancel(pedido, "c1", limite) is False  # bug: usa "<" em vez de "<="
    assert can_cancel_fixed(pedido, "c1", limite) is True


def test_cancelamento_concorda_antes_e_depois_do_limite():
    pedido = _pedido(10000)
    limite = CRIADO_EM + timedelta(hours=24)

    antes = limite - timedelta(seconds=1)
    depois = limite + timedelta(seconds=1)

    assert can_cancel(pedido, "c1", antes) == can_cancel_fixed(pedido, "c1", antes) is True
    assert can_cancel(pedido, "c1", depois) == can_cancel_fixed(pedido, "c1", depois) is False


def test_estorno_diverge_exatamente_na_metade_do_centavo():
    pedido = _pedido(5025)  # R$ 50,25: taxa de 2% = R$ 1,005, metade exata de centavo

    assert calculate_refund(pedido) == 4924  # bug: trunca em vez de arredondar
    assert calculate_refund_fixed(pedido) == 4925


def test_estorno_concorda_em_valores_redondos():
    for amount_cents in (1000, 9999, 10000, 15000, 20000, 25000, 50000, 100000):
        pedido = _pedido(amount_cents)
        assert calculate_refund(pedido) == calculate_refund_fixed(pedido)
