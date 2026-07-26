"""Acesso a dados de pedidos."""
import sqlite3

DB_PATH = "orders.db"


def get_order(order_id: int) -> dict | None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None
