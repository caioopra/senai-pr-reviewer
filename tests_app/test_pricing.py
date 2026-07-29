"""Testes rapidos de app/pricing.py (desconto, imposto, total, cupom)."""

import time
from decimal import Decimal

import pytest

from app.pricing import apply_coupon, calculate_discount, calculate_tax, calculate_total


@pytest.mark.parametrize("percent,esperado", [(0, 0), (10, 1000), (50, 5000), (80, 8000)])
def test_calculate_discount_percentuais_validos(percent, esperado):
    assert calculate_discount(10_000, percent) == esperado


@pytest.mark.parametrize("percent", [-1, 81, 100])
def test_calculate_discount_percentual_invalido_lanca_erro(percent):
    with pytest.raises(ValueError):
        calculate_discount(10_000, percent)


@pytest.mark.parametrize(
    "amount,taxa,esperado",
    [(10_000, Decimal("0.10"), 1000), (5_000, Decimal("0.05"), 250), (0, Decimal("0.20"), 0)],
)
def test_calculate_tax_valores_variados(amount, taxa, esperado):
    assert calculate_tax(amount, taxa) == esperado


def test_calculate_tax_arredonda_para_cima_na_metade():
    # 101 centavos * 50% = 50.5 -> arredonda pra 51 (ROUND_HALF_UP)
    assert calculate_tax(101, Decimal("0.5")) == 51


def test_calculate_total_combina_desconto_e_imposto():
    total = calculate_total(10_000, 10, Decimal("0.10"))
    # subtotal 10000 - desconto 1000 = 9000; imposto 10% sobre 9000 = 900
    assert total == 9_900


def test_calculate_total_sem_desconto_nem_imposto():
    assert calculate_total(5_000, 0, Decimal("0")) == 5_000


@pytest.mark.parametrize("subtotal", [100, 999, 10_000, 25_000, 1])
def test_calculate_total_e_sempre_nao_negativo(subtotal):
    assert calculate_total(subtotal, 10, Decimal("0.05")) >= 0


def test_apply_coupon_codigo_existente():
    cupons = {"PROMO10": 10.0}
    assert apply_coupon(10_000, "PROMO10", cupons) == 9_000


def test_apply_coupon_codigo_inexistente_nao_altera():
    assert apply_coupon(10_000, "NAO-EXISTE", {}) == 10_000


def test_apply_coupon_codigo_vazio():
    assert apply_coupon(10_000, "", {"PROMO10": 10.0}) == 10_000


# lentos de proposito (simulam validacao de campanha de desconto contra um
# catalogo externo), para a Demo 2 ter o que cortar num orcamento apertado
@pytest.mark.parametrize("percent", [5, 15, 25])
def test_calculate_discount_com_latencia_simulada(percent):
    time.sleep(0.5)
    assert calculate_discount(10_000, percent) >= 0
