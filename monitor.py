"""Monitor de processo PROA/SEI/SPI (Procergs).

Baixa a página de consulta pública, compara com a última versão salva
(state.json) e avisa por e-mail e WhatsApp (CallMeBot) se algo mudou.
"""
import difflib
import json
import os
import re
import smtplib
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://secweb.procergs.com.br/pra-aj4/public/proa_retorno_consulta_publica.xhtml"
STATE_FILE = Path(__file__).with_name("state.json")

PROCESSO = os.environ.get("PROCESSO", "22220000028662")
EMAIL_TO = os.environ.get("EMAIL_TO", "re.ltda@gmail.com")
WHATSAPP_PHONE = os.environ.get("WHATSAPP_PHONE", "5554996521151")  # formato internacional, sem +

SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "")

# Linhas fixas da página que não interessam na comparação
IGNORAR = {"Voltar", "Aplicação PROA", "/", "PROA Mobile", "PROA", "CONSULTA A PROCESSOS ADMINISTRATIVOS"}


def agora():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")


def buscar_pagina():
    r = requests.get(
        URL,
        params={"numeroProcesso": PROCESSO},
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"},
        timeout=60,
    )
    r.raise_for_status()
    return r.content


def extrair_linhas(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    linhas = [re.sub(r"\s+", " ", l).strip() for l in soup.get_text("\n").splitlines()]
    linhas = [l for l in linhas if l and l not in IGNORAR]
    if not any(l.startswith("Número do Processo") for l in linhas):
        raise RuntimeError("A página não trouxe os dados do processo (layout mudou ou acesso bloqueado).")
    return linhas


def carregar_estado():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return None


def salvar_estado(linhas):
    STATE_FILE.write_text(
        json.dumps({"linhas": linhas, "verificado_em": agora()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def enviar_email(assunto, corpo):
    if not (SMTP_USER and SMTP_PASSWORD):
        print("E-mail não configurado, pulando.")
        return False
    try:
        msg = EmailMessage()
        msg["Subject"] = assunto
        msg["From"] = SMTP_USER
        msg["To"] = EMAIL_TO
        msg.set_content(corpo)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
        print("E-mail enviado.")
        return True
    except Exception as e:
        print(f"Falha no e-mail: {e}")
        return False


def enviar_whatsapp(texto):
    if not CALLMEBOT_APIKEY:
        print("WhatsApp não configurado, pulando.")
        return False
    try:
        r = requests.get(
            "https://api.callmebot.com/whatsapp.php",
            params={"phone": WHATSAPP_PHONE, "text": texto[:900], "apikey": CALLMEBOT_APIKEY},
            timeout=60,
        )
        r.raise_for_status()
        print("WhatsApp enviado.")
        return True
    except Exception as e:
        print(f"Falha no WhatsApp: {e}")
        return False


def notificar(assunto, corpo):
    ok_email = enviar_email(assunto, corpo)
    ok_zap = enviar_whatsapp(f"{assunto}\n\n{corpo}")
    return ok_email or ok_zap


def descrever_mudancas(antigas, novas):
    saida = []
    for l in difflib.unified_diff(antigas, novas, lineterm="", n=0):
        if l.startswith(("---", "+++", "@@")):
            continue
        saida.append(("ANTES: " if l[0] == "-" else "AGORA: ") + l[1:])
    return "\n".join(saida)


def main():
    linhas = extrair_linhas(buscar_pagina())
    estado = carregar_estado()
    resumo = "\n".join(linhas)

    if estado is None:
        assunto = f"Monitor PROA iniciado - processo {PROCESSO}"
        corpo = f"Verificação de {agora()}.\nSituação atual:\n\n{resumo}"
        if not notificar(assunto, corpo):
            print("Nenhum aviso foi enviado; estado não salvo.")
            sys.exit(1)
        salvar_estado(linhas)
        return

    if estado["linhas"] == linhas:
        print(f"{agora()} - sem alterações.")
        return

    mudancas = descrever_mudancas(estado["linhas"], linhas)
    assunto = f"ATUALIZAÇÃO no processo {PROCESSO}"
    corpo = f"Verificação de {agora()}.\n\nO que mudou:\n{mudancas}\n\nSituação atual:\n{resumo}"
    if not notificar(assunto, corpo):
        print("Nenhum aviso foi enviado; estado não salvo (tentará de novo na próxima).")
        sys.exit(1)
    salvar_estado(linhas)


if __name__ == "__main__":
    main()
