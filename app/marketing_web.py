"""Páginas de aprovação. O link do e-mail só mostra; quem confirma é o botão (POST), para leitor automático de e-mail não aprovar sozinho."""
import html
import json
import os

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from . import db, marketing

rota = APIRouter(prefix="/marketing")
CAB = {"Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex", "Cache-Control": "no-store"}


def _pagina(corpo):
    return HTMLResponse("<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
                        "<title>Seu Tonico</title><style>body{font-family:Arial;max-width:600px;margin:24px auto;padding:0 16px;line-height:1.5}"
                        "button{font-size:18px;padding:14px 20px;border:0;border-radius:8px;background:#1f4e9e;color:#fff;margin:6px 6px 6px 0}"
                        "button.nao{background:#777}img{max-width:100%}</style></head><body>" + corpo + "</body></html>", headers=CAB)


def _ideia(token):
    r = db.rows("SELECT * FROM mk_ideias WHERE token=?", (token,))
    if not r:
        raise HTTPException(404, "não encontrado")
    return r[0]


def _arquivo(token, tipo=None):
    r = db.rows("SELECT * FROM mk_arquivos WHERE token=?", (token,))
    if not r or (tipo and r[0]["tipo"] != tipo) or not os.path.exists(r[0]["caminho"]):
        raise HTTPException(404, "não encontrado")
    return r[0]


@rota.get("/ideia/{token}")
def ver_ideia(token: str):
    r = _ideia(token)
    i = json.loads(r["dados"])
    e = html.escape
    corpo = (f"<h1>{e(i['titulo'])}</h1><p>{e(i['por_que'])}</p><p><b>Fala:</b> “{e(i['fala'])}”</p>"
             f"<p><b>Legenda Renan:</b> {e(i['legenda_renan'])}</p><p><b>Legenda G NUNES:</b> {e(i['legenda_gnunes'])}</p>")
    if r["status"] in ("pendente", "erro"):
        corpo += (f"<form method='post' action='/marketing/ideia/{token}/aprovar'><button>Aprovar e produzir</button></form>"
                  f"<form method='post' action='/marketing/ideia/{token}/recusar'><button class='nao'>Não gostei</button></form>")
    else:
        corpo += f"<p><b>Situação:</b> {e(r['status'])}</p>"
    return _pagina(corpo)


@rota.post("/ideia/{token}/{acao}")
def decidir(token: str, acao: str, tarefas: BackgroundTasks):
    _ideia(token)
    if acao not in ("aprovar", "recusar"):
        raise HTTPException(404, "não encontrado")
    novo = "aprovada" if acao == "aprovar" else "recusada"
    db.execute("UPDATE mk_ideias SET status=?, erro=NULL WHERE token=? AND status IN ('pendente','erro')", (novo, token))
    if acao == "aprovar":
        tarefas.add_task(marketing.produzir_pendentes)
        return _pagina("<h1>Aprovado!</h1><p>Quando o vídeo ficar pronto, ele chega no seu e-mail.</p>")
    return _pagina("<h1>Certo, descartei essa.</h1>")


@rota.get("/personagem/{token}")
def ver_personagem(token: str):
    _arquivo(token, "personagem")
    return _pagina(f"<h1>Usar este Seu Tonico?</h1><img src='/marketing/arquivo/{token}'>"
                   f"<form method='post' action='/marketing/personagem/{token}'><button>Sim, usar este</button></form>")


@rota.post("/personagem/{token}")
def escolher_personagem(token: str, tarefas: BackgroundTasks):
    marketing._cfg("personagem", _arquivo(token, "personagem")["caminho"])
    tarefas.add_task(marketing.produzir_pendentes)
    return _pagina("<h1>Pronto!</h1><p>Esse é o Seu Tonico oficial.</p>")


@rota.get("/arquivo/{token}")
def baixar(token: str):
    return FileResponse(_arquivo(token)["caminho"], headers=CAB)
