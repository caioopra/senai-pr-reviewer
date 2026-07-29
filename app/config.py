"""Configuracao de negocio do acme/orders-api: janelas, taxas e limites
centrais que os outros modulos importam.

Nao confundir com src/pr_reviewer/config.py: aquele configura o AGENTE que
revisa PRs, este aqui e do SISTEMA SOB TESTE (acme/orders-api)."""

from dataclasses import dataclass

JANELA_CANCELAMENTO_HORAS = 24
TAXA_ESTORNO_PADRAO = "0.02"
LIMITE_RESERVA_ESTOQUE_DIAS = 3
CANAIS_NOTIFICACAO = ["email", "sms", "push"]
CANAL_PADRAO = "email"
LIMITE_TENTATIVAS_NOTIFICACAO = 3
PAGINA_EXPORT_PADRAO = 100
MOEDA_PADRAO = "BRL"


@dataclass
class FeatureFlags:
    exportar_em_lote: bool = True
    notificar_por_sms: bool = False
    aplicar_novo_calculo_imposto: bool = True
