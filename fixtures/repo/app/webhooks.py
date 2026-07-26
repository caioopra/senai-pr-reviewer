"""Dispatcher de webhooks para eventos de pedidos."""
import httpx

TIMEOUT = 5.0


def dispatch(url: str, payload: dict) -> bool:
    """Envia o payload do webhook e retorna se deu certo."""
    client = httpx.Client(timeout=TIMEOUT)
    resp = client.post(url, json=payload)
    return resp.status_code == 200
