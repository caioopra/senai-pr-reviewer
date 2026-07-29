"""Reserva e baixa de estoque do acme/orders-api, com suporte a multiplos
depositos (a reserva cai no deposito de maior prioridade com saldo
suficiente, e segue pros demais em ordem se o primeiro nao tiver saldo)."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.config import LIMITE_RESERVA_ESTOQUE_DIAS


@dataclass
class Warehouse:
    id: str
    priority: int
    stock: dict[str, int] = field(default_factory=dict)


@dataclass
class Reservation:
    order_id: str
    warehouse_id: str
    sku: str
    quantity: int
    created_at: datetime
    status: str = "reservado"  # reservado, baixado, liberado, expirado


class InsufficientStockError(Exception):
    pass


def _ordered_warehouses(warehouses: list[Warehouse]) -> list[Warehouse]:
    return sorted(warehouses, key=lambda w: w.priority)


def reserve_stock(
    order_id: str, sku: str, quantity: int, warehouses: list[Warehouse], now: datetime
) -> Reservation:
    """Reserva no primeiro deposito (por prioridade) com saldo suficiente."""
    if quantity <= 0:
        raise ValueError("quantidade deve ser positiva")

    for warehouse in _ordered_warehouses(warehouses):
        disponivel = warehouse.stock.get(sku, 0)
        if disponivel >= quantity:
            warehouse.stock[sku] = disponivel - quantity
            return Reservation(
                order_id=order_id,
                warehouse_id=warehouse.id,
                sku=sku,
                quantity=quantity,
                created_at=now,
            )

    raise InsufficientStockError(f"sem saldo para {quantity}x {sku} em nenhum deposito")


def is_expired(reservation: Reservation, now: datetime) -> bool:
    prazo = reservation.created_at + timedelta(days=LIMITE_RESERVA_ESTOQUE_DIAS)
    return reservation.status == "reservado" and now > prazo


def release_reservation(reservation: Reservation, warehouses: list[Warehouse], now: datetime) -> Reservation:
    """Libera a reserva de volta pro deposito, se ainda nao tiver expirado nem sido baixada."""
    if reservation.status != "reservado":
        raise ValueError(f"reserva em status '{reservation.status}' nao pode ser liberada")
    if is_expired(reservation, now):
        reservation.status = "expirado"
        return reservation

    for warehouse in warehouses:
        if warehouse.id == reservation.warehouse_id:
            warehouse.stock[reservation.sku] = warehouse.stock.get(reservation.sku, 0) + reservation.quantity
            break
    reservation.status = "liberado"
    return reservation


def deduct_reservation(reservation: Reservation, now: datetime) -> Reservation:
    """Confirma a baixa definitiva do estoque reservado (pedido foi entregue)."""
    if reservation.status != "reservado":
        raise ValueError(f"reserva em status '{reservation.status}' nao pode ser baixada")
    if is_expired(reservation, now):
        raise ValueError("reserva expirada nao pode ser baixada, libere e reserve de novo")
    reservation.status = "baixado"
    return reservation


def total_available(sku: str, warehouses: list[Warehouse]) -> int:
    return sum(w.stock.get(sku, 0) for w in warehouses)


def transfer_stock(sku: str, quantity: int, origin: Warehouse, destination: Warehouse) -> None:
    """Transferencia manual entre depositos (reposicao)."""
    disponivel = origin.stock.get(sku, 0)
    if disponivel < quantity:
        raise InsufficientStockError(f"deposito {origin.id} nao tem {quantity}x {sku} para transferir")
    origin.stock[sku] = disponivel - quantity
    destination.stock[sku] = destination.stock.get(sku, 0) + quantity
