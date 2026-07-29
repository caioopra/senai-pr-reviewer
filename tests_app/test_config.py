"""Testes rapidos de app/config.py (constantes e feature flags)."""

from app.config import (
    CANAIS_NOTIFICACAO,
    CANAL_PADRAO,
    FeatureFlags,
    JANELA_CANCELAMENTO_HORAS,
    LIMITE_TENTATIVAS_NOTIFICACAO,
)


def test_canal_padrao_esta_na_lista_de_canais():
    assert CANAL_PADRAO in CANAIS_NOTIFICACAO


def test_janela_cancelamento_e_positiva():
    assert JANELA_CANCELAMENTO_HORAS > 0


def test_limite_tentativas_notificacao_e_positivo():
    assert LIMITE_TENTATIVAS_NOTIFICACAO > 0


def test_feature_flags_valores_padrao():
    flags = FeatureFlags()
    assert flags.exportar_em_lote is True
    assert flags.notificar_por_sms is False


def test_feature_flags_e_customizavel():
    flags = FeatureFlags(notificar_por_sms=True)
    assert flags.notificar_por_sms is True
