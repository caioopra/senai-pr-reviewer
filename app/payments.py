"""Cliente do provedor de pagamento externo do acme/orders-api (stub de demo:
a integracao real chamaria a API do provedor por HTTP)."""


class PaymentProviderError(Exception):
    """Erro de comunicacao com o provedor de pagamento (rede, provedor fora do ar)."""


class PaymentProvider:
    def refund(self, order_id: str, amount_cents: int) -> dict:
        raise NotImplementedError("integracao real fica fora do escopo desta demo")
