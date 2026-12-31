"""Imagem (Nano Banana) e vídeo (Gemini Omni Flash) do Google, com teto de gasto por mês."""
import base64
import logging
from urllib.parse import urlparse

import httpx

from . import ads, config, db

log = logging.getLogger("gemini")
HOST = "generativelanguage.googleapis.com"
URL = f"https://{HOST}/v1beta/interactions"
# estimativas com folga, só para o teto interno (a conta oficial é a do Google)
CUSTO_IMAGEM, CUSTO_SEG_VIDEO = 0.10, 0.10


def disponivel() -> bool:
    return bool(config.GEMINI_API_KEY)


def gasto_mes() -> float:
    return round(db.rows("SELECT coalesce(sum(usd),0) t FROM mk_gastos WHERE substr(data,1,7)=?", (ads.hoje()[:7],))[0]["t"], 2)


def _reservar(usd: float, o_que: str):
    if gasto_mes() + usd > config.MK_TETO_USD_MES + 1e-9:
        raise PermissionError(f"teto do mês atingido (US$ {config.MK_TETO_USD_MES:.2f}); nada foi gerado")
    db.execute("INSERT INTO mk_gastos (data, usd, descricao) VALUES (?,?,?)", (ads.hoje(), usd, o_que))


def _achar(obj, tipo):
    """Último bloco {"type": tipo, data|uri} dentro da saída do modelo."""
    achado = None
    if isinstance(obj, dict):
        if obj.get("type") == tipo and (obj.get("data") or obj.get("uri")):
            return obj
        for v in obj.values():
            achado = _achar(v, tipo) or achado
    elif isinstance(obj, list):
        for v in obj:
            achado = _achar(v, tipo) or achado
    return achado


def _chamar(corpo: dict, tipo: str) -> bytes:
    cab = {"x-goog-api-key": config.GEMINI_API_KEY}
    r = httpx.post(URL, headers=cab, json=corpo, timeout=600)
    if r.status_code >= 300:
        raise RuntimeError(f"Google recusou ({r.status_code}): {r.text[:300]}")
    saida = [p for p in r.json().get("steps", []) if p.get("type") == "model_output"]
    bloco = _achar(saida, tipo)
    if not bloco:
        raise RuntimeError(f"o Google não devolveu {tipo} (pode ter sido barrado pelo filtro)")
    if bloco.get("data"):
        return base64.b64decode(bloco["data"])
    if urlparse(bloco["uri"]).hostname != HOST:
        raise RuntimeError("endereço de download inesperado")
    d = httpx.get(bloco["uri"], headers=cab, timeout=300, follow_redirects=True)
    d.raise_for_status()
    return d.content


def _entrada(texto: str, referencia: bytes | None) -> list:
    partes = [{"type": "text", "text": texto}]
    if referencia:
        partes.append({"type": "image", "mime_type": "image/png", "data": base64.b64encode(referencia).decode()})
    return partes


def imagem(texto: str, referencia: bytes | None = None, formato: str = "4:5") -> bytes:
    _reservar(CUSTO_IMAGEM, "imagem")
    return _chamar({"model": config.GEMINI_MODELO_IMAGEM, "store": False, "input": _entrada(texto, referencia),
                    "response_format": {"type": "image", "mime_type": "image/png", "aspect_ratio": formato, "image_size": "1K"}}, "image")


def video(texto: str, referencia: bytes, segundos: int = 10) -> bytes:
    _reservar(CUSTO_SEG_VIDEO * segundos, f"vídeo {segundos}s")
    return _chamar({"model": config.GEMINI_MODELO_VIDEO, "store": False,
                    "input": _entrada("The character is <IMAGE_REF_0>. " + texto, referencia),
                    "response_format": {"type": "video", "aspect_ratio": "9:16", "resolution": "720p", "duration": f"{segundos}s"},
                    "generation_config": {"video_config": {"task": "reference_to_video"}}}, "video")
