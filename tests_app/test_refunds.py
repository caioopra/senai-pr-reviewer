"""Testes rapidos de app/refunds.py (calculo e processamento do estorno).

Evita de proposito os valores que cruzam o bug de arredondamento plantado:
quem prova esse bug e tests/test_boundary.py, na suite do agente (ver
README, secao 'os bugs plantados')."""

import time
from datetime import timedelta

import pytest

from app.payments import PaymentProvider
from app.refunds import calculate_refund, refund_order


class FakeProvider(PaymentProvider):
    def __init__(self):
        self.chamadas = []

    def refund(self, order_id, amount_cents):
        self.chamadas.append((order_id, amount_cents))
        return {"status": "ok"}


@pytest.mark.parametrize(
    "amount_cents,esperado",
    [(1_000, 980), (9_999, 9799), (15_000, 14700), (0, 0), (100, 98)],
)
def test_calculate_refund_valores_redondos(make_order, amount_cents, esperado):
    order = make_order(amount_cents=amount_cents)
    assert calculate_refund(order) == esperado


def test_refund_order_cancela_e_processa(make_order, now):
    order = make_order()
    provider = FakeProvider()
    resultado = refund_order(order, "cust-1", now + timedelta(hours=1), provider)
    assert resultado.status == "reembolsado"
    assert len(provider.chamadas) == 1


def test_refund_order_chama_provider_com_valor_correto(make_order, now):
    order = make_order(amount_cents=10_000)
    provider = FakeProvider()
    refund_order(order, "cust-1", now + timedelta(hours=1), provider)
    assert provider.chamadas[0][1] == 9_800


def test_refund_order_fora_da_janela_lanca_erro(make_order, now):
    order = make_order()
    provider = FakeProvider()
    with pytest.raises(ValueError):
        refund_order(order, "cust-1", now + timedelta(hours=25), provider)


def test_refund_order_ator_errado_lanca_erro(make_order, now):
    order = make_order()
    provider = FakeProvider()
    with pytest.raises(ValueError):
        refund_order(order, "outro", now + timedelta(hours=1), provider)


@pytest.mark.parametrize("amount_cents", [500, 2_500, 50_000, 123_00])
def test_calculate_refund_e_sempre_menor_que_o_valor_original(make_order, amount_cents):
    order = make_order(amount_cents=amount_cents)
    assert calculate_refund(order) < amount_cents


def test_calculate_refund_nunca_e_negativo(make_order):
    order = make_order(amount_cents=1)
    assert calculate_refund(order) >= 0


def test_refund_order_provider_recebe_order_id_correto(make_order, now):
    order = make_order(id="ORD-XYZ")
    provider = FakeProvider()
    refund_order(order, "cust-1", now + timedelta(hours=1), provider)
    assert provider.chamadas[0][0] == "ORD-XYZ"


# lentos de proposito (simulam latencia do provedor de pagamento), para a
# Demo 2 ter o que cortar num orcamento apertado
@pytest.mark.parametrize("_i", range(2))
def test_refund_order_com_latencia_simulada(make_order, now, _i):
    time.sleep(0.3)
    order = make_order()
    provider = FakeProvider()
    assert refund_order(order, "cust-1", now + timedelta(hours=1), provider).status == "reembolsado"
