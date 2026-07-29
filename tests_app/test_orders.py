"""Testes rapidos de app/orders.py (regras de cancelamento)."""

import time
from datetime import timedelta

import pytest

from app.orders import Order, can_cancel, cancel_order


def test_dono_pode_cancelar_dentro_da_janela(make_order, now):
    order = make_order()
    assert can_cancel(order, "cust-1", now + timedelta(hours=1)) is True


def test_outro_ator_nao_pode_cancelar(make_order, now):
    order = make_order()
    assert can_cancel(order, "outro-cliente", now + timedelta(hours=1)) is False


def test_pedido_ja_cancelado_nao_pode_cancelar_de_novo(make_order, now):
    order = make_order(status="cancelado")
    assert can_cancel(order, "cust-1", now + timedelta(hours=1)) is False


def test_pedido_ja_reembolsado_nao_pode_cancelar(make_order, now):
    order = make_order(status="reembolsado")
    assert can_cancel(order, "cust-1", now + timedelta(hours=1)) is False


@pytest.mark.parametrize("horas", [1, 5, 10, 20, 23])
def test_can_cancel_dentro_da_janela_varias_horas(make_order, now, horas):
    order = make_order()
    assert can_cancel(order, "cust-1", now + timedelta(hours=horas)) is True


@pytest.mark.parametrize("horas", [25, 30, 48, 72])
def test_can_cancel_fora_da_janela_varias_horas(make_order, now, horas):
    order = make_order()
    assert can_cancel(order, "cust-1", now + timedelta(hours=horas)) is False


def test_cancel_order_marca_status_cancelado(make_order, now):
    order = make_order()
    resultado = cancel_order(order, "cust-1", now + timedelta(hours=1))
    assert resultado.status == "cancelado"


def test_cancel_order_fora_da_janela_lanca_erro(make_order, now):
    order = make_order()
    with pytest.raises(ValueError):
        cancel_order(order, "cust-1", now + timedelta(hours=25))


def test_cancel_order_ator_errado_lanca_erro(make_order, now):
    order = make_order()
    with pytest.raises(ValueError):
        cancel_order(order, "outro-cliente", now + timedelta(hours=1))


def test_order_status_default_e_criado(now):
    order = Order(id="ORD-9", customer_id="c9", created_at=now, amount_cents=500)
    assert order.status == "criado"


@pytest.mark.parametrize("amount_cents", [0, 1, 100, 999_999])
def test_order_aceita_varios_valores_de_amount(now, amount_cents):
    order = Order(id="ORD-9", customer_id="c9", created_at=now, amount_cents=amount_cents)
    assert order.amount_cents == amount_cents


def test_cancel_order_retorna_o_mesmo_objeto(make_order, now):
    order = make_order()
    resultado = cancel_order(order, "cust-1", now + timedelta(hours=1))
    assert resultado is order


# lentos de proposito (simulam consulta ao historico do pedido), para a
# Demo 2 ter o que cortar num orcamento apertado
@pytest.mark.parametrize("_i", range(2))
def test_cancel_order_com_latencia_simulada(make_order, now, _i):
    time.sleep(0.3)
    order = make_order()
    assert cancel_order(order, "cust-1", now + timedelta(hours=1)).status == "cancelado"
