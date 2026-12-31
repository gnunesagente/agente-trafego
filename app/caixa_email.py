"""Lê as respostas do dono por e-mail (IMAP do Gmail da G NUNES) e passa para o gerente responder na hora."""
import email
import imaplib
import logging
import re
from email.header import decode_header, make_header
from email.utils import parseaddr

from . import config

log = logging.getLogger("caixa_email")

CORTES = [r"^\s*>", r"^\s*(Em|On)\s.+(escreveu|wrote)\s*:?\s*$", r"^\s*(De|From)\s*:", r"^-{2,}\s*(Mensagem original|Original Message)",
          r"^_{5,}", r"^\s*Enviado do meu", r"^\s*Sent from my", r"^\s*Obter o Outlook"]


def ligado() -> bool:
    return bool(config.IMAP_SENHA and config.IMAP_USER)


def limpar_resposta(texto: str) -> str:
    """Tira a parte citada do e-mail anterior: fica só o que o dono escreveu."""
    linhas = []
    for l in (texto or "").replace("\r", "").split("\n"):
        if any(re.match(p, l, re.I) for p in CORTES):
            break
        linhas.append(l)
    return "\n".join(linhas).strip()[:3000]


def _texto(msg) -> str:
    partes = msg.walk() if msg.is_multipart() else [msg]
    html_txt = ""
    for p in partes:
        if p.get_content_maintype() == "multipart" or "attachment" in str(p.get("Content-Disposition", "")):
            continue
        dados = p.get_payload(decode=True) or b""
        t = dados.decode(p.get_content_charset() or "utf-8", "replace")
        if p.get_content_type() == "text/plain":
            return t
        if p.get_content_type() == "text/html" and not html_txt:
            t = re.sub(r"(?is)<(style|script).*?</\1>", "", t)
            t = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", t)
            html_txt = re.sub(r"<[^>]+>", "", t)
            html_txt = re.sub(r"&nbsp;", " ", html_txt)
    return html_txt


def buscar() -> list:
    """Devolve [(remetente, assunto, texto)] das respostas novas do dono e marca como lidas."""
    if not ligado():
        return []
    novas = []
    m = imaplib.IMAP4_SSL(config.IMAP_HOST)
    try:
        m.login(config.IMAP_USER, config.IMAP_SENHA)
        m.select("INBOX")
        _, ids = m.search(None, "UNSEEN")
        for i in (ids[0].split() if ids and ids[0] else [])[-30:]:
            _, d = m.fetch(i, "(BODY.PEEK[])")
            msg = email.message_from_bytes(d[0][1])
            de = parseaddr(msg.get("From", ""))[1].lower()
            assunto = str(make_header(decode_header(msg.get("Subject", ""))))
            if de not in config.DONO_EMAILS or "agentes" not in assunto.lower():
                continue          # não é resposta do dono à conversa: deixa como não lido
            m.store(i, "+FLAGS", "\\Seen")
            texto = limpar_resposta(_texto(msg))
            if texto:
                novas.append((de, assunto, texto))
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return novas
