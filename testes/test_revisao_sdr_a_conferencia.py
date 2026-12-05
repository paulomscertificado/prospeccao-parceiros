"""Revisão de 05/12/2026 (conferência dos passos sdr-a1 e sdr-a2): o envio junta numa linha o assunto com qualquer
quebra de linha (não só \\r e \\n) e o aviso do WhatsApp parado fala do servidor, não mais do ligar_nuvem.bat de um
computador. Nada acessa a internet."""

from datetime import timedelta

import pytest

from app import alertas, arquivo_env, config
from app.banco import agora, gravar_config, ler_config, sessao
from app.integracoes import email_smtp


# ---------------------------------------------------------------- Assunto com outras quebras de linha (sdr-filas-3)

@pytest.mark.parametrize("quebra", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\r\n "])
def test_envio_junta_o_assunto_com_qualquer_quebra_de_linha(monkeypatch, quebra):
    """O email_smtp.enviar só juntava \\r e \\n: com \\u2028, \\x85, \\x0b... (nome de empresa colado de outro programa,
    texto com o separador de linha do Unicode) o msg["Subject"] ainda dava ValueError, que não é ErroEmail: na fila
    automática, o toque com esse assunto parava a fila de e-mail inteira a cada rodada."""
    enviados = []

    class SMTPFalso:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, usuario, senha):
            pass

        def send_message(self, msg):
            enviados.append(msg)

    monkeypatch.setattr(arquivo_env, "carregar_do_banco", lambda forcar=False: None)
    for nome, valor in (("SMTP_HOST", "smtp.exemplo.com.br"), ("SMTP_PORTA", 587),
                        ("SMTP_USUARIO", "vendas@exemplo.com.br"), ("SMTP_SENHA", "senha-de-teste"),
                        ("SMTP_REMETENTE", "vendas@exemplo.com.br"), ("EMAIL_DOMINIO", "exemplo.com.br")):
        monkeypatch.setattr(config, nome, valor)
    monkeypatch.setattr(email_smtp.smtplib, "SMTP", SMTPFalso)
    email_smtp.enviar("lead@exemplo.com.br", f"Parceria com a Contabil{quebra}Exemplo", "Olá!", com_rodape=False)
    assert enviados[0]["Subject"] == "Parceria com a Contabil Exemplo"


# ---------------------------------------------------------------- Aviso do WhatsApp parado (sdr-filas-8)

def test_aviso_do_whatsapp_parado_fala_do_servidor(cliente, monkeypatch):
    """O aviso mandava "ligar o computador ... e abrir o ligar_nuvem.bat do WhatsApp Leads": desde 18/11/2026 ele roda
    no servidor, e ligado também num computador os dois disputam os mesmos números."""
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    with sessao() as db:
        antes = ler_config(db, "wl_status")
        gravar_config(db, "wl_status", {"conectado": True, "visto_em": (agora() - timedelta(minutes=20)).isoformat()})
    try:
        with sessao() as db:
            ponte = alertas.problemas_agora(db)["ponte"]
        texto = ponte["texto"]
        assert ponte["titulo"] == "WhatsApp parado: o WhatsApp Leads não responde"  # era "o computador do WhatsApp..."
        assert "ligar_nuvem.bat" not in texto and "ligar o computador" not in texto
        assert "systemctl status whatsapp-leads" in texto and "Não abra o WhatsApp Leads num computador" in texto
    finally:
        with sessao() as db:
            gravar_config(db, "wl_status", antes)
