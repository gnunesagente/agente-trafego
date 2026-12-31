"""Envio do relatório por e-mail (Resend ou SMTP)."""
import html
import logging
import re
import smtplib
from email.mime.text import MIMEText

import httpx

from . import config

log = logging.getLogger("email")


def _negrito(t: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)


def texto_para_html(texto: str) -> str:
    """Monta HTML de verdade (parágrafos, títulos, listas): o Outlook ignora quebra de linha em texto puro."""
    partes, lista = [], []

    def fecha_lista():
        if lista:
            partes.append("<ul style='margin:4px 0 10px 18px;padding:0'>" + "".join(lista) + "</ul>")
            lista.clear()

    for linha in (texto or "").splitlines():
        crua = linha.strip()
        if not crua:
            fecha_lista()
            continue
        seg = _negrito(html.escape(crua))
        m = re.match(r"^(#{1,6})\s+(.*)", crua)
        if m:
            fecha_lista()
            tam = {1: 20, 2: 17}.get(len(m.group(1)), 15)
            partes.append(f"<p style='font-size:{tam}px;font-weight:bold;margin:16px 0 6px'>{_negrito(html.escape(m.group(2)))}</p>")
        elif re.match(r"^([-*•]|\d+[.)])\s+", crua):
            lista.append("<li style='margin:2px 0'>" + _negrito(html.escape(re.sub(r"^([-*•]|\d+[.)])\s+", "", crua))) + "</li>")
        elif set(crua) <= set("-=_—"):
            fecha_lista()
            partes.append("<hr style='border:0;border-top:1px solid #ddd;margin:12px 0'>")
        else:
            fecha_lista()
            partes.append(f"<p style='margin:0 0 8px'>{seg}</p>")
    fecha_lista()
    return ("<div style='font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#222;max-width:720px'>"
            + "".join(partes) + "</div>")


def enviar(assunto: str, texto: str, html_pronto: str | None = None) -> bool:
    corpo_html = html_pronto or texto_para_html(texto)
    if config.RESEND_API_KEY:
        r = httpx.post("https://api.resend.com/emails", timeout=30, headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"},
                       json={"from": config.EMAIL_DE, "to": [config.EMAIL_PARA], "subject": assunto, "text": texto, "html": corpo_html})
        if r.status_code < 300:
            return True
        log.error("Resend falhou: %s %s", r.status_code, r.text[:300])
    if config.SMTP_HOST and config.SMTP_USER:
        msg = MIMEText(corpo_html, "html", "utf-8")
        msg["Subject"], msg["From"], msg["To"] = assunto, config.SMTP_USER, config.EMAIL_PARA
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
            s.starttls(); s.login(config.SMTP_USER, config.SMTP_PASS); s.send_message(msg)
        return True
    log.warning("nenhum envio de e-mail configurado; relatório ficou só no banco")
    return False
