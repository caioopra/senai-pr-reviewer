# variants/base e variants/fixed simulam a branch base e a branch head de um
# PR real que corrigiria estes bugs; aqui sao copias estaticas para as demos
# rodarem offline, sem precisar de um repositorio git de verdade por baixo.
"""Regras de cancelamento de pedido do acme/orders-api (branch base: bug de fronteira)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

JANELA_CANCELAMENTO = timedelta(hours=24)


@dataclass
class Order:
    id: str
    customer_id: str
    created_at: datetime
    amount_cents: int
    status: str = "criado"  # criado, cancelado, reembolsado


def can_cancel(order: Order, actor: str, now: datetime) -> bool:
    """O dono do pedido pode cancelar em ate 24 horas apos a criacao."""
    if order.customer_id != actor:
        return False
    if order.status != "criado":
        return False
    return now - order.created_at < JANELA_CANCELAMENTO


def cancel_order(order: Order, actor: str, now: datetime) -> Order:
    if not can_cancel(order, actor, now):
        raise ValueError("pedido fora da janela de cancelamento ou ator sem permissao")
    order.status = "cancelado"
    return order
