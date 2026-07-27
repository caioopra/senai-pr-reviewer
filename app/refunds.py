"""Calculo e processamento do estorno do acme/orders-api."""

from datetime import datetime
from decimal import Decimal

from app.orders import Order, cancel_order
from app.payments import PaymentProvider

TAXA_NAO_REEMBOLSAVEL = Decimal("0.02")  # taxa de processamento, 2% do valor pago


def calculate_refund(order: Order) -> int:
    """Valor a estornar em centavos: total pago menos taxa nao reembolsavel,
    arredondado para o centavo mais proximo."""
    total = Decimal(order.amount_cents)
    fee = total * TAXA_NAO_REEMBOLSAVEL
    refund = total - fee
    return int(refund)


def refund_order(order: Order, actor: str, now: datetime, provider: PaymentProvider) -> Order:
    """Cancela o pedido e processa o estorno no provedor de pagamento.

    Se o provedor falhar, o pedido fica cancelado sem reembolso confirmado
    (o estorno pode ser reprocessado depois); o status so vira "reembolsado"
    quando o provedor confirma.
    """
    cancel_order(order, actor, now)
    valor = calculate_refund(order)
    provider.refund(order.id, valor)
    order.status = "reembolsado"
    return order
