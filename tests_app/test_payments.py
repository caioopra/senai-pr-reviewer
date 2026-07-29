"""Testes rapidos de app/payments.py (contrato do provedor de pagamento)."""

import time

import pytest

from app.payments import PaymentProvider, PaymentProviderError


class FakeProvider(PaymentProvider):
    def __init__(self, deve_falhar: bool = False):
        self.deve_falhar = deve_falhar
        self.chamadas: list[tuple[str, int]] = []

    def refund(self, order_id: str, amount_cents: int) -> dict:
        if self.deve_falhar:
            raise PaymentProviderError("provedor fora do ar")
        self.chamadas.append((order_id, amount_cents))
        return {"status": "ok", "order_id": order_id, "amount_cents": amount_cents}


def test_payment_provider_base_lanca_not_implemented():
    provider = PaymentProvider()
    with pytest.raises(NotImplementedError):
        provider.refund("ORD-1", 1000)


def test_fake_provider_registra_chamada():
    provider = FakeProvider()
    provider.refund("ORD-1", 1000)
    assert provider.chamadas == [("ORD-1", 1000)]


def test_fake_provider_devolve_status_ok():
    provider = FakeProvider()
    resultado = provider.refund("ORD-1", 1000)
    assert resultado["status"] == "ok"


def test_fake_provider_falha_lanca_payment_provider_error():
    provider = FakeProvider(deve_falhar=True)
    with pytest.raises(PaymentProviderError):
        provider.refund("ORD-1", 1000)


def test_payment_provider_error_e_excecao():
    assert issubclass(PaymentProviderError, Exception)


@pytest.mark.parametrize("valor", [0, 100, 999_999])
def test_fake_provider_aceita_varios_valores(valor):
    provider = FakeProvider()
    resultado = provider.refund("ORD-1", valor)
    assert resultado["amount_cents"] == valor


def test_fake_provider_multiplas_chamadas_acumulam():
    provider = FakeProvider()
    provider.refund("ORD-1", 100)
    provider.refund("ORD-2", 200)
    assert len(provider.chamadas) == 2


# lentos de proposito (simulam latencia do provedor externo), para a Demo 2
# ter o que cortar num orcamento apertado
@pytest.mark.parametrize("_i", range(2))
def test_fake_provider_com_latencia_simulada(_i):
    time.sleep(0.5)
    provider = FakeProvider()
    assert provider.refund("ORD-1", 100)["status"] == "ok"
