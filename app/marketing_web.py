"""Páginas de aprovação. O link do e-mail só mostra; quem confirma é o botão (POST), para leitor automático de e-mail não aprovar sozinho."""
import html
import json
import os

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from . import ads, config, db, marketing, postagem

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
             f"<p><b>Legenda:</b> {e(marketing.legenda(i))}</p>")
    arq = marketing.arquivos(r["id"]) if r["status"] == "pronta" else {}
    if arq.get("video"):
        corpo += f"<video controls style='max-width:100%' src='/marketing/arquivo/{arq['video']}'></video>"
    elif arq.get("imagem"):
        corpo += f"<img src='/marketing/arquivo/{arq['imagem']}'>"
    if r["post_erro"] and not r["postada_em"]:
        corpo += f"<p><b>Falhou:</b> {e(r['post_erro'])}</p>"
    if r["status"] in ("pendente", "erro"):
        corpo += (f"<form method='post' action='/marketing/ideia/{token}/aprovar'><button>Aprovar e produzir</button></form>"
                  f"<form method='post' action='/marketing/ideia/{token}/recusar'><button class='nao'>Não gostei</button></form>")
    elif r["status"] == "pronta" and not r["postada_em"] and r["post_status"] == "postando":
        corpo += "<p>Está sendo postado agora.</p>"
    elif r["status"] == "pronta" and not r["postada_em"] and r["liberada_em"] and not r["post_erro"]:
        corpo += (f"<p>Liberado. Sai um por dia, às 9h15.</p><form method='post' action='/marketing/ideia/{token}/segurar'><button class='nao'>Segurar este post</button></form>")
    elif r["status"] == "pronta" and not r["postada_em"]:
        if postagem.ligado():
            corpo += (f"<form method='post' action='/marketing/ideia/{token}/liberar'><button>{'Tentar postar de novo' if r['post_erro'] else 'Liberar para postar'}</button></form>"
                      f"<form method='post' action='/marketing/ideia/{token}/recusar'><button class='nao'>Não quero postar</button></form>")
        corpo += f"<form method='post' action='/marketing/ideia/{token}/postada'><button>Já postei</button></form>"
    else:
        corpo += f"<p><b>Situação:</b> {e(r['status'])}</p>"
    return _pagina(corpo)


@rota.post("/ideia/{token}/{acao}")
def decidir(token: str, acao: str, tarefas: BackgroundTasks):
    _ideia(token)
    if acao == "postada":
        db.execute("UPDATE mk_ideias SET postada_em=? WHERE token=? AND status='pronta'", (ads.hoje(), token))
        return _pagina("<h1>Anotado, bom trabalho!</h1>")
    if acao == "liberar":
        r = _ideia(token)
        if not postagem.ligado() or r["status"] != "pronta" or r["postada_em"] or r["post_status"] == "postando":
            return _pagina("<h1>Não deu para liberar</h1><p>A postagem está desligada ou este post já saiu.</p>")
        if r["post_erro"]:
            tarefas.add_task(marketing.publicar, r["id"])
            return _pagina("<h1>Tentando de novo</h1><p>Você recebe um e-mail com o resultado.</p>")
        db.execute("UPDATE mk_ideias SET liberada_em=? WHERE id=?", (ads.hoje(), r["id"]))
        return _pagina("<h1>Liberado!</h1><p>Sai um post por dia, às 9h15.</p>")
    if acao == "segurar":
        db.execute("UPDATE mk_ideias SET liberada_em=NULL WHERE token=? AND postada_em IS NULL AND post_status IS NULL", (token,))
        return _pagina("<h1>Certo, segurei este post.</h1>")
    if acao == "recusar" and _ideia(token)["status"] == "pronta":
        db.execute("UPDATE mk_ideias SET status='recusada', liberada_em=NULL WHERE token=? AND postada_em IS NULL AND coalesce(post_status,'')<>'postando'", (token,))
        return _pagina("<h1>Certo, este não vai ser postado.</h1>")
    if acao not in ("aprovar", "recusar"):
        raise HTTPException(404, "não encontrado")
    novo = "aprovada" if acao == "aprovar" else "recusada"
    db.execute("UPDATE mk_ideias SET status=?, erro=NULL WHERE token=? AND status IN ('pendente','erro')", (novo, token))
    if acao == "aprovar":
        tarefas.add_task(marketing.produzir_pendentes)
        return _pagina("<h1>Aprovado!</h1><p>Quando a arte ficar pronta, ela chega no seu e-mail.</p>")
    return _pagina("<h1>Certo, descartei essa.</h1>")


@rota.get("/semana/{lote}")
def ver_semana(lote: str):
    ideias = db.rows("SELECT * FROM mk_ideias WHERE lote=? ORDER BY publicar_em", (lote,))
    if not ideias:
        raise HTTPException(404, "não encontrado")
    corpo = "<h1>Posts da semana</h1>"
    for r in ideias:
        i = json.loads(r["dados"])
        corpo += (f"<hr><h3>{r['publicar_em'][8:]}/{r['publicar_em'][5:7]} – {html.escape(r['formato'])}: {html.escape(i['titulo'])}</h3>"
                  f"<p>“{html.escape(i['fala'])}”</p><p><b>Legenda:</b> {html.escape(marketing.legenda(i))}</p>"
                  f"<p>Situação: {html.escape(r['status'])} – <a href='/marketing/ideia/{r['token']}'>decidir só este</a></p>")
    if any(r["status"] == "pendente" for r in ideias):
        corpo += f"<hr><form method='post' action='/marketing/semana/{lote}'><button>Aprovar todos os pendentes</button></form>"
    return _pagina(corpo)


@rota.post("/semana/{lote}")
def aprovar_semana(lote: str, tarefas: BackgroundTasks):
    db.execute("UPDATE mk_ideias SET status='aprovada' WHERE lote=? AND status='pendente'", (lote,))
    tarefas.add_task(marketing.produzir_pendentes)
    return _pagina("<h1>Semana aprovada!</h1><p>Quando a arte ficar pronta, você recebe por e-mail para conferir.</p>")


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


def _senha(senha):
    if not config.WA_VERIFY_TOKEN or senha != config.WA_VERIFY_TOKEN:
        raise HTTPException(403, "senha inválida")


@rota.get("/novo-rosto")
def novo_rosto_pagina(senha: str = ""):
    _senha(senha)
    return _pagina("<h1>Como você quer o Seu Tonico?</h1>"
                   f"<form method='post' action='/marketing/novo-rosto'><input type='hidden' name='senha' value='{html.escape(senha)}'>"
                   "<textarea name='pedido' rows='5' style='width:100%;font-size:16px' placeholder='Ex.: mais novo, uns 40 anos, sem bigode, mais forte, rosto mais sério, camisa laranja da obra'></textarea>"
                   "<br><button>Fazer 3 novas opções</button></form>")


@rota.post("/novo-rosto")
async def novo_rosto(request: Request, tarefas: BackgroundTasks):
    from urllib.parse import parse_qs
    d = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
    _senha(d.get("senha", ""))
    tarefas.add_task(marketing.refazer_personagem, d.get("pedido", ""))
    return _pagina("<h1>Pedido recebido</h1><p>Em uns 2 minutos chegam 3 opções novas no seu e-mail.</p>")


@rota.get("/arquivo/{token}")
def baixar(token: str):
    return FileResponse(_arquivo(token)["caminho"], headers=CAB)
