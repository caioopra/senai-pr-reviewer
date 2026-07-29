"""Calculo de preco: subtotal, desconto e imposto do acme/orders-api."""

from decimal import ROUND_HALF_UP, Decimal

DESCONTO_MAXIMO_PERCENTUAL = 80


def calculate_discount(subtotal_cents: int, percent: float) -> int:
    """Desconto em centavos. Percentual negativo ou acima do maximo e recusado."""
    if percent < 0 or percent > DESCONTO_MAXIMO_PERCENTUAL:
        raise ValueError(f"desconto deve estar entre 0 e {DESCONTO_MAXIMO_PERCENTUAL}%")
    return int(Decimal(subtotal_cents) * Decimal(str(percent)) / Decimal(100))


def calculate_tax(amount_cents: int, tax_rate: Decimal) -> int:
    """Imposto em centavos, arredondado para o centavo mais proximo."""
    valor = Decimal(amount_cents) * tax_rate
    return int(valor.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_total(subtotal_cents: int, discount_percent: float, tax_rate: Decimal) -> int:
    """Total: subtotal menos desconto, mais imposto sobre o valor ja com desconto."""
    desconto = calculate_discount(subtotal_cents, discount_percent)
    com_desconto = subtotal_cents - desconto
    imposto = calculate_tax(com_desconto, tax_rate)
    return com_desconto + imposto


def apply_coupon(subtotal_cents: int, coupon_code: str, coupons: dict[str, float]) -> int:
    """Aplica cupom de desconto adicional, se o codigo existir na tabela."""
    percent = coupons.get(coupon_code)
    if percent is None:
        return subtotal_cents
    desconto = calculate_discount(subtotal_cents, percent)
    return subtotal_cents - desconto
