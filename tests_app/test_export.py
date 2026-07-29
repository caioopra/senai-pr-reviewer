"""Testes rapidos de app/export.py (exportacao de pedidos)."""

import time
from datetime import datetime

import pytest

from app.export import OrderRepository, export_orders, export_orders_csv
from app.orders import Order


@pytest.fixture
def now():
    return datetime(2026, 1, 15, 12, 0, 0)


@pytest.fixture
def orders(now):
    return [
        Order(id="ORD-1", customer_id="c1", created_at=now, amount_cents=1000),
        Order(id="ORD-2", customer_id="c2", created_at=now, amount_cents=2000, status="cancelado"),
    ]


@pytest.fixture
def repo(orders):
    return OrderRepository(orders=orders, customers={"c1": {"nome": "Ana"}, "c2": {"nome": "Bruno"}})


def test_export_orders_uma_linha_por_pedido(orders, repo):
    linhas = export_orders(orders, repo)
    assert len(linhas) == 2


def test_export_orders_inclui_nome_do_cliente(orders, repo):
    linhas = export_orders(orders, repo)
    assert linhas[0]["cliente"] == "Ana"
    assert linhas[1]["cliente"] == "Bruno"


def test_export_orders_cliente_sem_nome_usa_desconhecido(orders):
    repo = OrderRepository(orders=orders, customers={"c1": {}, "c2": {"nome": "Bruno"}})
    linhas = export_orders(orders, repo)
    assert linhas[0]["cliente"] == "desconhecido"


def test_export_orders_lista_vazia():
    repo = OrderRepository(orders=[], customers={})
    assert export_orders([], repo) == []


def test_export_orders_preserva_status(orders, repo):
    linhas = export_orders(orders, repo)
    assert linhas[1]["status"] == "cancelado"


def test_export_orders_csv_tem_cabecalho(orders, repo):
    csv = export_orders_csv(orders, repo)
    assert csv.startswith("pedido_id,cliente,valor_centavos,status")


def test_export_orders_csv_uma_linha_por_pedido_mais_cabecalho(orders, repo):
    csv = export_orders_csv(orders, repo)
    assert len(csv.splitlines()) == 3


def test_export_orders_cliente_inexistente_lanca_erro(orders):
    repo = OrderRepository(orders=orders, customers={"c1": {"nome": "Ana"}})
    with pytest.raises(KeyError):
        export_orders(orders, repo)


# lento de proposito (simula exportacao de um lote grande, N+1 de verdade),
# para a Demo 2 ter o que cortar num orcamento apertado
def test_export_orders_lote_grande():
    time.sleep(0.25)
    now = datetime(2026, 1, 15, 12, 0, 0)
    orders = [Order(id=f"ORD-{i}", customer_id="c1", created_at=now, amount_cents=100) for i in range(50)]
    repo = OrderRepository(orders=orders, customers={"c1": {"nome": "Ana"}})
    linhas = export_orders(orders, repo)
    assert len(linhas) == 50
