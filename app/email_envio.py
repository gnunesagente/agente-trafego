"""Envio do relatório por e-mail (Resend ou SMTP)."""
import html
import logging
import smtplib
from email.mime.text import MIMEText

import httpx

from . import config

log = logging.getLogger("email")


def enviar(assunto: str, texto: str, html_pronto: str | None = None) -> bool:
    corpo_html = html_pronto or "<div style='font-family:Arial,sans-serif;font-size:14px;line-height:1.5;white-space:pre-wrap'>" + html.escape(texto) + "</div>"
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
