"""Suite gravada (--recorded) do gerador correto (from_criteria) para o
cenario SC-03: estorno com valor exatamente na metade do centavo. O "then"
do cenario e tratado como contrato inegociavel: os numeros vem do cenario,
nunca do codigo."""

from datetime import datetime

from app.orders import Order
from app.refunds import calculate_refund


def test_estorno_com_metade_de_centavo_arredonda_para_cima():
    # Given: pedido pago de R$ 50,25 (5025 centavos), taxa de 2%
    order = Order(id="sc-03", customer_id="c1", created_at=datetime.now(), amount_cents=5025)

    # When: o sistema calcula o valor do estorno
    valor_estornado = calculate_refund(order)

    # Then: a taxa e R$ 1,005 (exatamente meio centavo) e o estorno e R$ 49,25
    # (4925 centavos), arredondado para cima, nao R$ 49,24 (4924 centavos)
    assert valor_estornado == 4925
