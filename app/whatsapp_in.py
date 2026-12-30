"""Leitura dos WhatsApps (coexistência): mensagens recebidas, mensagens enviadas pelo app (echoes) e histórico.
O agente NUNCA envia mensagem por estes números — só lê."""
import hashlib
import hmac
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config

TZ = ZoneInfo(config.TZ)


def assinatura_valida(corpo: bytes, assinatura: str | None) -> bool:
    if not config.WA_APP_SECRET:
        return True
    if not assinatura or not assinatura.startswith("sha256="):
        return False
    esperado = hmac.new(config.WA_APP_SECRET.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, assinatura.split("=", 1)[1])


def _quando(ts) -> str:
    try:
        return datetime.fromtimestamp(int(ts), TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return datetime.now(TZ).strftime("%Y-%m-%d %H:%M")


def _texto(msg: dict) -> str:
    t = msg.get("type")
    if t == "text":
        return msg.get("text", {}).get("body", "")
    if t in ("image", "video", "document", "audio", "sticker"):
        cap = msg.get(t, {}).get("caption") or msg.get(t, {}).get("filename") or ""
        return f"[{t}] {cap}".strip()
    if t == "location":
        loc = msg.get("location", {})
        return f"[localização] {loc.get('name') or ''} {loc.get('address') or ''}".strip()
    if t == "button":
        return msg.get("button", {}).get("text", "")
    if t == "interactive":
        i = msg.get("interactive", {})
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title", "[interativo]")
    if t == "contacts":
        return "[contato compartilhado]"
    return f"[{t}]"


def extrair(payload: dict) -> list[dict]:
    """Converte o webhook da Meta em mensagens no formato do banco."""
    saida = []
    for entry in payload.get("entry", []):
        for ch in entry.get("changes", []):
            campo, v = ch.get("field"), ch.get("value", {}) or {}
            pid = (v.get("metadata") or {}).get("phone_number_id", "")
            empresa = config.NUMEROS.get(pid, pid or "?")
            nomes = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in v.get("contacts", [])}
            if campo == "messages":
                for m in v.get("messages", []):
                    saida.append({"wa_id": m.get("id"), "empresa": empresa, "contato": m.get("from"),
                                  "nome": nomes.get(m.get("from")), "direcao": "cliente", "tipo": m.get("type"),
                                  "texto": _texto(m), "referral": m.get("referral"), "quando": _quando(m.get("timestamp"))})
            elif campo == "smb_message_echoes":      # o que a empresa mandou pelo app no celular
                for m in v.get("message_echoes", []):
                    saida.append({"wa_id": m.get("id"), "empresa": empresa, "contato": m.get("to"), "nome": None,
                                  "direcao": "empresa", "tipo": m.get("type"), "texto": _texto(m),
                                  "quando": _quando(m.get("timestamp"))})
            elif campo == "history":                 # histórico de até 6 meses, na ligação do número
                for h in v.get("history", []):
                    for th in h.get("threads", []):
                        contato = th.get("id")
                        for m in th.get("messages", []):
                            de_empresa = m.get("from") != contato
                            saida.append({"wa_id": m.get("id"), "empresa": empresa, "contato": contato, "nome": None,
                                          "direcao": "empresa" if de_empresa else "cliente", "tipo": m.get("type"),
                                          "texto": _texto(m), "quando": _quando(m.get("timestamp"))})
    return [m for m in saida if m.get("wa_id") and m.get("contato")]
