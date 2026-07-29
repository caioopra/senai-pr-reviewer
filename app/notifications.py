"""Envio de aviso ao cliente do acme/orders-api: escolhe canal, formata
mensagem e tenta reenvio nos demais canais em caso de falha do provedor."""

from dataclasses import dataclass, field
from datetime import datetime

from app.config import CANAIS_NOTIFICACAO, CANAL_PADRAO, LIMITE_TENTATIVAS_NOTIFICACAO


class NotificationError(Exception):
    pass


@dataclass
class Customer:
    id: str
    email: str | None = None
    phone: str | None = None
    push_token: str | None = None
    preferred_channel: str | None = None
    opted_out: list[str] = field(default_factory=list)


@dataclass
class NotificationResult:
    channel: str
    attempts: int
    delivered: bool
    error: str | None = None


TEMPLATES = {
    "pedido_criado": "Seu pedido {order_id} foi criado.",
    "pedido_cancelado": "Seu pedido {order_id} foi cancelado.",
    "estorno_processado": "Estorno de R$ {valor} do pedido {order_id} processado.",
    "estoque_indisponivel": "Item do pedido {order_id} esta temporariamente indisponivel.",
}


def pick_channel(customer: Customer) -> str:
    """Escolhe o canal: preferencia do cliente > primeiro disponivel na ordem
    de CANAIS_NOTIFICACAO > padrao, pulando canais sem contato ou com opt-out."""
    if customer.preferred_channel and customer.preferred_channel not in customer.opted_out:
        if _contact_for(customer, customer.preferred_channel):
            return customer.preferred_channel

    for canal in CANAIS_NOTIFICACAO:
        if canal in customer.opted_out:
            continue
        if _contact_for(customer, canal):
            return canal

    return CANAL_PADRAO


def _contact_for(customer: Customer, channel: str) -> str | None:
    if channel == "email":
        return customer.email
    if channel == "sms":
        return customer.phone
    if channel == "push":
        return customer.push_token
    return None


def render_message(template_key: str, **kwargs) -> str:
    template = TEMPLATES.get(template_key)
    if template is None:
        raise NotificationError(f"template desconhecido: {template_key}")
    try:
        return template.format(**kwargs)
    except KeyError as exc:
        raise NotificationError(f"parametro faltando pro template {template_key}: {exc}") from exc


class NotificationProvider:
    """Stub de demo: a integracao real chamaria o provedor de email/sms/push por HTTP."""

    def send(self, channel: str, contact: str, message: str) -> bool:
        raise NotImplementedError("integracao real fica fora do escopo desta demo")


def notify_customer(
    customer: Customer,
    template_key: str,
    provider: NotificationProvider,
    now: datetime,
    max_attempts: int = LIMITE_TENTATIVAS_NOTIFICACAO,
    **template_kwargs,
) -> NotificationResult:
    """Tenta enviar no canal escolhido; se falhar, tenta os demais canais
    disponiveis em ordem, ate max_attempts tentativas no total."""
    channel = pick_channel(customer)
    message = render_message(template_key, **template_kwargs)

    tentativas = 0
    canais_tentados: list[str] = []
    ultimo_erro = None
    canais_candidatos = [channel] + [c for c in CANAIS_NOTIFICACAO if c != channel]

    for canal in canais_candidatos:
        if tentativas >= max_attempts:
            break
        if canal in customer.opted_out:
            continue
        contato = _contact_for(customer, canal)
        if not contato:
            continue

        canais_tentados.append(canal)
        tentativas += 1
        try:
            entregue = provider.send(canal, contato, message)
        except Exception as exc:  # provedor fora do ar, timeout, etc.
            ultimo_erro = str(exc)
            continue

        if entregue:
            return NotificationResult(channel=canal, attempts=tentativas, delivered=True)
        ultimo_erro = "provedor recusou a entrega"

    return NotificationResult(
        channel=canais_tentados[-1] if canais_tentados else channel,
        attempts=tentativas,
        delivered=False,
        error=ultimo_erro or "nenhum canal de contato disponivel",
    )
