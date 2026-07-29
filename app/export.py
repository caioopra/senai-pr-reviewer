"""Exportacao de pedidos do acme/orders-api em lote, para relatorio externo."""

from dataclasses import dataclass

from app.orders import Order


@dataclass
class OrderRepository:
    """Stub de acesso a dados: a versao real seria uma consulta SQL."""

    orders: list[Order]
    customers: dict[str, dict]

    def get_customer(self, customer_id: str) -> dict:
        # BUG plantado: uma consulta por pedido em vez de lote/join - o N+1
        # que a Demo 1/3 apontam neste arquivo (deixado sem correcao de
        # proposito, para o perfil "alto" da Demo 3 ter o que escalonar)
        return self.customers[customer_id]


def export_orders(orders: list[Order], repo: OrderRepository) -> list[dict]:
    """Monta uma linha de exportacao por pedido, com o nome do cliente."""
    linhas = []
    for order in orders:
        cliente = repo.get_customer(order.customer_id)  # 1 consulta por pedido: N+1
        linhas.append(
            {
                "pedido_id": order.id,
                "cliente": cliente.get("nome", "desconhecido"),
                "valor_centavos": order.amount_cents,
                "status": order.status,
            }
        )
    return linhas


def export_orders_csv(orders: list[Order], repo: OrderRepository) -> str:
    linhas = export_orders(orders, repo)
    cabecalho = "pedido_id,cliente,valor_centavos,status"
    corpo = "\n".join(
        f"{l['pedido_id']},{l['cliente']},{l['valor_centavos']},{l['status']}" for l in linhas
    )
    return f"{cabecalho}\n{corpo}"
