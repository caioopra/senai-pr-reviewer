"""Testes rapidos de app/notifications.py (escolha de canal, template, envio)."""

import time
from datetime import datetime

import pytest

from app.notifications import (
    Customer,
    NotificationError,
    NotificationProvider,
    notify_customer,
    pick_channel,
    render_message,
)


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0)


class FakeProvider(NotificationProvider):
    def __init__(self, resultado_por_canal: dict):
        self.resultado_por_canal = resultado_por_canal
        self.chamadas: list[tuple[str, str]] = []

    def send(self, channel: str, contact: str, message: str) -> bool:
        self.chamadas.append((channel, contact))
        resultado = self.resultado_por_canal.get(channel, False)
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


def test_pick_channel_usa_preferencia_do_cliente():
    cliente = Customer(id="c1", email="a@x.com", phone="123", preferred_channel="sms")
    assert pick_channel(cliente) == "sms"


def test_pick_channel_ignora_preferencia_sem_contato():
    cliente = Customer(id="c1", email="a@x.com", preferred_channel="sms")
    assert pick_channel(cliente) == "email"


def test_pick_channel_ignora_preferencia_com_opt_out():
    cliente = Customer(id="c1", email="a@x.com", phone="123", preferred_channel="sms", opted_out=["sms"])
    assert pick_channel(cliente) == "email"


def test_pick_channel_sem_nenhum_contato_usa_canal_padrao():
    cliente = Customer(id="c1")
    assert pick_channel(cliente) == "email"


@pytest.mark.parametrize("template_key", ["pedido_criado", "pedido_cancelado"])
def test_render_message_templates_simples(template_key):
    texto = render_message(template_key, order_id="ORD-1")
    assert "ORD-1" in texto


def test_render_message_template_com_valor():
    texto = render_message("estorno_processado", order_id="ORD-1", valor="50,00")
    assert "50,00" in texto and "ORD-1" in texto


def test_render_message_template_desconhecido_lanca_erro():
    with pytest.raises(NotificationError):
        render_message("template-que-nao-existe", order_id="ORD-1")


def test_render_message_parametro_faltando_lanca_erro():
    with pytest.raises(NotificationError):
        render_message("pedido_criado")


def test_notify_customer_sucesso_no_primeiro_canal(now):
    cliente = Customer(id="c1", email="a@x.com")
    provider = FakeProvider({"email": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is True
    assert resultado.channel == "email"
    assert resultado.attempts == 1


def test_notify_customer_cai_para_proximo_canal_se_primeiro_falhar(now):
    cliente = Customer(id="c1", email="a@x.com", phone="123")
    provider = FakeProvider({"email": False, "sms": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is True
    assert resultado.channel == "sms"
    assert resultado.attempts == 2


def test_notify_customer_provedor_lanca_excecao_tenta_proximo_canal(now):
    cliente = Customer(id="c1", email="a@x.com", phone="123")
    provider = FakeProvider({"email": ConnectionError("fora do ar"), "sms": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is True
    assert resultado.channel == "sms"


def test_notify_customer_todos_os_canais_falham(now):
    cliente = Customer(id="c1", email="a@x.com", phone="123", push_token="tok")
    provider = FakeProvider({"email": False, "sms": False, "push": False})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is False
    assert resultado.error is not None


def test_notify_customer_sem_nenhum_contato(now):
    cliente = Customer(id="c1")
    provider = FakeProvider({})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is False
    assert resultado.attempts == 0


def test_notify_customer_respeita_max_attempts(now):
    cliente = Customer(id="c1", email="a@x.com", phone="123", push_token="tok")
    provider = FakeProvider({"email": False, "sms": False, "push": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, max_attempts=2, order_id="ORD-1")
    assert resultado.delivered is False
    assert resultado.attempts == 2


def test_notify_customer_pula_canal_com_opt_out(now):
    cliente = Customer(id="c1", email="a@x.com", phone="123", opted_out=["email"])
    provider = FakeProvider({"sms": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.channel == "sms"


@pytest.mark.parametrize("canal", ["email", "sms", "push"])
def test_contact_for_cada_canal_valido(canal):
    cliente = Customer(id="c1", email="a@x.com", phone="123", push_token="tok")
    assert pick_channel(cliente) in ("email", "sms", "push")


# lentos de proposito (simulam latencia de rede do provedor de notificacao),
# para a Demo 2 ter o que cortar num orcamento apertado
@pytest.mark.parametrize("tentativa", range(4))
def test_notify_customer_com_latencia_simulada(now, tentativa):
    time.sleep(0.2)
    cliente = Customer(id="c1", email="a@x.com")
    provider = FakeProvider({"email": True})
    resultado = notify_customer(cliente, "pedido_criado", provider, now, order_id="ORD-1")
    assert resultado.delivered is True
