"""Testes rapidos de app/inventory.py (reserva, liberacao e baixa de estoque)."""

import time
from datetime import datetime, timedelta

import pytest

from app.inventory import (
    InsufficientStockError,
    Warehouse,
    deduct_reservation,
    is_expired,
    release_reservation,
    reserve_stock,
    total_available,
    transfer_stock,
)


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 1, 15, 12, 0, 0)


@pytest.fixture
def warehouses():
    return [
        Warehouse(id="sp", priority=1, stock={"sku-1": 10, "sku-2": 0}),
        Warehouse(id="rj", priority=2, stock={"sku-1": 5, "sku-2": 20}),
    ]


def test_reserve_stock_usa_deposito_de_maior_prioridade(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    assert reserva.warehouse_id == "sp"
    assert warehouses[0].stock["sku-1"] == 7


def test_reserve_stock_cai_para_proximo_deposito_sem_saldo(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-2", 5, warehouses, now)
    assert reserva.warehouse_id == "rj"


def test_reserve_stock_sem_saldo_em_nenhum_deposito_lanca_erro(warehouses, now):
    with pytest.raises(InsufficientStockError):
        reserve_stock("ORD-1", "sku-3", 1, warehouses, now)


@pytest.mark.parametrize("quantidade", [0, -1, -10])
def test_reserve_stock_quantidade_invalida_lanca_erro(warehouses, now, quantidade):
    with pytest.raises(ValueError):
        reserve_stock("ORD-1", "sku-1", quantidade, warehouses, now)


def test_is_expired_dentro_do_prazo(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 1, warehouses, now)
    assert is_expired(reserva, now + timedelta(days=1)) is False


def test_is_expired_apos_o_prazo(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 1, warehouses, now)
    assert is_expired(reserva, now + timedelta(days=5)) is True


def test_release_reservation_devolve_estoque(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    release_reservation(reserva, warehouses, now + timedelta(hours=1))
    assert warehouses[0].stock["sku-1"] == 10
    assert reserva.status == "liberado"


def test_release_reservation_expirada_marca_status_expirado(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    release_reservation(reserva, warehouses, now + timedelta(days=10))
    assert reserva.status == "expirado"


def test_release_reservation_ja_liberada_lanca_erro(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    release_reservation(reserva, warehouses, now + timedelta(hours=1))
    with pytest.raises(ValueError):
        release_reservation(reserva, warehouses, now + timedelta(hours=2))


def test_deduct_reservation_confirma_baixa(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    deduct_reservation(reserva, now + timedelta(hours=1))
    assert reserva.status == "baixado"


def test_deduct_reservation_expirada_lanca_erro(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    with pytest.raises(ValueError):
        deduct_reservation(reserva, now + timedelta(days=10))


def test_deduct_reservation_ja_baixada_lanca_erro(warehouses, now):
    reserva = reserve_stock("ORD-1", "sku-1", 3, warehouses, now)
    deduct_reservation(reserva, now + timedelta(hours=1))
    with pytest.raises(ValueError):
        deduct_reservation(reserva, now + timedelta(hours=2))


def test_total_available_soma_todos_os_depositos(warehouses):
    assert total_available("sku-1", warehouses) == 15


def test_total_available_sku_sem_estoque_em_nenhum_deposito(warehouses):
    assert total_available("sku-desconhecido", warehouses) == 0


def test_transfer_stock_move_entre_depositos(warehouses):
    origem, destino = warehouses
    transfer_stock("sku-1", 3, origem, destino)
    assert origem.stock["sku-1"] == 7
    assert destino.stock["sku-1"] == 8


def test_transfer_stock_sem_saldo_suficiente_lanca_erro(warehouses):
    origem, destino = warehouses
    with pytest.raises(InsufficientStockError):
        transfer_stock("sku-1", 999, origem, destino)


@pytest.mark.parametrize("prioridades", [(1, 2), (2, 1), (1, 1)])
def test_ordered_warehouses_respeita_prioridade(now, prioridades):
    p1, p2 = prioridades
    armazens = [
        Warehouse(id="a", priority=p1, stock={"sku-x": 10}),
        Warehouse(id="b", priority=p2, stock={"sku-x": 10}),
    ]
    reserva = reserve_stock("ORD-1", "sku-x", 1, armazens, now)
    esperado = "a" if p1 <= p2 else "b"
    assert reserva.warehouse_id == esperado


# lentos de proposito (simulam custo de checar varios depositos em cascata),
# para a Demo 2 ter o que cortar num orcamento apertado
@pytest.mark.parametrize("tentativa", range(3))
def test_reserve_stock_repetido_e_estavel(warehouses, now, tentativa):
    time.sleep(0.15)
    reserva = reserve_stock("ORD-1", "sku-2", 1, warehouses, now)
    assert reserva.status == "reservado"


def test_multiplas_reservas_consomem_estoque_progressivamente(warehouses, now):
    time.sleep(0.2)
    for _ in range(3):
        reserve_stock("ORD-1", "sku-1", 2, warehouses, now)
    assert warehouses[0].stock["sku-1"] == 4
