"""Publicação na Página do Facebook e no Instagram da MN. Só publica post que o dono LIBEROU depois de ver a arte pronta.
A chave vai sempre no cabeçalho (nunca no endereço), para não aparecer em registro nem em mensagem de erro."""
import logging
import time

import httpx

from . import config

log = logging.getLogger("postagem")
GRAPH = "https://graph.facebook.com/v27.0"
ESPERA_S, TENTATIVAS = 10, 60


class Recusado(RuntimeError):
    """A Meta respondeu com erro: com certeza não publicou."""


class Incerto(RuntimeError):
    """Sem resposta clara: pode ter publicado. Precisa olhar antes de tentar de novo."""


def configurado() -> bool:
    return bool(config.META_TOKEN and config.META_PAGINA_ID and config.META_INSTAGRAM_ID)


def ligado() -> bool:
    return config.META_POSTAGEM and configurado()


def _pedir(metodo, caminho, chave, dados=None):
    try:
        r = httpx.request(metodo, f"{GRAPH}/{caminho}", headers={"Authorization": f"Bearer {chave}"}, timeout=180,
                          **({"params": dados} if metodo == "GET" else {"data": dados}))
    except httpx.HTTPError as ex:
        raise Incerto(f"a Meta não respondeu ({type(ex).__name__})") from None
    try:
        corpo = r.json()
    except ValueError:
        corpo = None
    corpo = corpo if isinstance(corpo, dict) else {}
    if r.status_code >= 500:
        raise Incerto(f"erro interno da Meta ({r.status_code})")
    if r.status_code >= 400 or "error" in corpo:
        e = corpo.get("error") or {}
        raise Recusado(f"a Meta recusou ({r.status_code}, código {e.get('code')}): {e.get('error_user_msg') or e.get('message') or 'sem detalhe'}"[:300])
    return corpo


def _chave_pagina() -> str:
    c = _pedir("GET", config.META_PAGINA_ID, config.META_TOKEN, {"fields": "name,access_token"}).get("access_token")
    if not c:
        raise Recusado("a chave não tem permissão na Página")
    return c


def testar() -> dict:
    """Só lê; não publica nada."""
    res = {}
    for nome, fn in (("Facebook", _chave_pagina),
                     ("Instagram", lambda: _pedir("GET", config.META_INSTAGRAM_ID, config.META_TOKEN, {"fields": "username"}))):
        try:
            fn()
            res[nome] = "OK"
        except RuntimeError as ex:
            res[nome] = str(ex)
    return res


def _id(corpo, *campos):
    for c in campos:
        if corpo.get(c):
            return str(corpo[c])
    raise Incerto("a Meta não confirmou a publicação")


def facebook(legenda: str, url: str, video: bool) -> str:
    chave = _chave_pagina()
    if video:
        return _id(_pedir("POST", f"{config.META_PAGINA_ID}/videos", chave, {"file_url": url, "description": legenda}), "id")
    return _id(_pedir("POST", f"{config.META_PAGINA_ID}/photos", chave, {"url": url, "caption": legenda}), "post_id", "id")


def instagram(legenda: str, url: str, video: bool) -> str:
    ig, chave = config.META_INSTAGRAM_ID, config.META_TOKEN
    dados = {"caption": legenda} | ({"media_type": "REELS", "video_url": url, "share_to_feed": "true"} if video else {"image_url": url})
    # até aqui nada aparece no perfil: é só o preparo, então falha nesta parte é segura para repetir
    try:
        caixa = _id(_pedir("POST", f"{ig}/media", chave, dados), "id")
        for _ in range(TENTATIVAS):
            s = _pedir("GET", caixa, chave, {"fields": "status_code"}).get("status_code")
            if s == "FINISHED":
                break
            if s in ("ERROR", "EXPIRED"):
                raise Recusado("o Instagram não aceitou o arquivo")
            time.sleep(ESPERA_S)
        else:
            raise Recusado("o Instagram demorou demais para preparar o arquivo")
    except Incerto as ex:
        raise Recusado(f"falhou no preparo: {ex}") from None
    return _id(_pedir("POST", f"{ig}/media_publish", chave, {"creation_id": caixa}), "id")
