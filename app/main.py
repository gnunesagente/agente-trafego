"""Servidor do Agente de Tráfego: recebe (só lê) as conversas dos dois WhatsApps e roda a análise diária."""
import asyncio
import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import caixa_email, espiao, vendedor, ads, agent, conexao_wa, config, db, email_envio, equipe, gerente, marketing, marketing_web, postagem, whatsapp_in

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)      # não registrar endereços completos das chamadas
log = logging.getLogger("main")
agenda = AsyncIOScheduler(timezone=config.TZ)
_rodando = asyncio.Lock()


def pausado() -> bool:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return bool(config.PAUSA_ATE) and datetime.now(ZoneInfo(config.TZ)).strftime("%Y-%m-%d %H:%M") < config.PAUSA_ATE


async def rodar_relatorio():
    if pausado():
        return
    if _rodando.locked():
        return
    async with _rodando:
        try:
            texto = await asyncio.to_thread(agent.rodar_dia, marketing.resumo())
            ok = await asyncio.to_thread(equipe.relatorio_na_conversa, texto or "(sem relatório)")
            db.execute("UPDATE relatorios SET enviado=? WHERE id=(SELECT max(id) FROM relatorios)", (1 if ok else 0,))
            log.info("relatório do dia pronto (e-mail %s)", "enviado" if ok else "NÃO enviado")
        except Exception:
            log.exception("falha no relatório do dia")
            await asyncio.to_thread(email_envio.enviar, "Gestor de tráfego: o relatório de hoje falhou",
                                    "O relatório não ficou pronto hoje. Veja o registro no Railway.")


async def rodar_marketing():
    if pausado():
        return
    try:
        n = await asyncio.to_thread(marketing.buscar_ideias)
        log.info("marketing: %s ideias enviadas", n)
    except Exception:
        log.exception("falha no agente de tendências")
        await asyncio.to_thread(email_envio.enviar, "Seu Tonico: as ideias desta semana falharam", "Veja o registro no Railway.")


async def produzir_marketing():
    if pausado():
        return
    try:
        await asyncio.to_thread(marketing.autonomo)
        await asyncio.to_thread(marketing.produzir_pendentes)
    except Exception:
        log.exception("falha no agente de criação")


async def gerente_ronda():
    if pausado():
        return
    laco = asyncio.get_running_loop()
    refazer = lambda: asyncio.run_coroutine_threadsafe(rodar_relatorio(), laco).result(timeout=1200)
    try:
        await asyncio.to_thread(gerente.ronda, refazer)
    except Exception:
        log.exception("falha na ronda do gerente")


async def gerente_estudo():
    if pausado():
        return
    try:
        await asyncio.to_thread(gerente.estudar)
    except Exception:
        log.exception("falha no estudo do gerente")


async def post_do_dia():
    if pausado() and db.rows("SELECT 1 FROM mk_ideias WHERE postada_em IS NOT NULL LIMIT 1"):
        return          # na pausa só sai o 1º post, para testar
    try:
        await asyncio.to_thread(marketing.post_do_dia)
    except Exception:
        log.exception("falha no post do dia")


_rodada_trava = asyncio.Lock()


async def gerente_rodada():
    if pausado():
        return
    """De hora em hora (6h às 21h): o gerente com IA confere, cobra a equipe e manda a conversa por e-mail."""
    if _rodada_trava.locked() or _rodando.locked():
        return
    async with _rodada_trava:
        try:
            await asyncio.to_thread(equipe.rodada)
        except Exception:
            log.exception("falha na rodada do gerente")


async def conferir_meta():
    if not postagem.configurado():
        log.info("Postagem na Meta: aguardando a chave META_TOKEN")
        return
    res = await asyncio.to_thread(postagem.testar)
    log.info("Teste da Meta: %s | postagem: %s", res, "LIGADA" if postagem.ligado() else "desligada")


async def conferir_ads():
    if not ads.disponivel():
        log.info("Google Ads ainda não configurado")
        return
    res = await asyncio.to_thread(ads.testar_acesso)
    log.info("Teste do Google Ads: %s | só leitura: %s", res, "sim" if config.GADS_SOMENTE_LEITURA else "NÃO")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    conexao_wa.init()
    agenda.add_job(rodar_relatorio, "cron", hour=config.HORA_RELATORIO, minute=config.MINUTO_RELATORIO, id="relatorio")
    marketing.init()
    gerente.init()
    equipe.init()
    agenda.add_job(gerente_estudo, "cron", hour=6, minute=30, id="gerente_estudo")
    agenda.add_job(gerente_ronda, "cron", minute="5,35", id="gerente_ronda")
    agenda.add_job(gerente_rodada, "cron", hour="6-21", minute=15, id="gerente_rodada")
    espiao.init()
    vendedor.init()
    if not db.rows("SELECT 1 FROM aprendizados WHERE tema='estilo_vendas'"):
        asyncio.get_event_loop().call_later(60, lambda: asyncio.ensure_future(vendedor_estudo()))
    agenda.add_job(espiao_rodada, "cron", day_of_week="mon-sat", hour="7,10,13,16,19", minute=40, id="espiao")
    agenda.add_job(vendedor_responder, "interval", minutes=2, id="vendedor_respostas")
    agenda.add_job(vendedor_estudo, "cron", day_of_week="sun", hour=20, minute=0, id="vendedor_estudo")
    agenda.add_job(vendedor_contatos, "cron", day_of_week="mon-sat", hour="9,14", minute=0, id="vendedor_contatos")
    if caixa_email.ligado():
        agenda.add_job(ler_emails_do_dono, "interval", minutes=2, id="emails_dono")
    log.info("Respostas por e-mail: %s", "ligadas (%s)" % config.IMAP_USER if caixa_email.ligado() else "desligadas (falta IMAP_SENHA)")
    if config.MK_ATIVO:
        agenda.add_job(rodar_marketing, "cron", day_of_week="mon", hour=8, minute=10, id="tendencias")
        agenda.add_job(produzir_marketing, "interval", minutes=30, id="criacao")
        agenda.add_job(post_do_dia, "cron", hour=9, minute=15, id="post_do_dia")
    agenda.start()
    log.info("Marketing: %s | criação de imagem/vídeo: %s", "ligado" if config.MK_ATIVO else "desligado",
             "pronta" if config.GEMINI_API_KEY else "aguardando a chave do Google AI")
    log.info("Agente de Tráfego iniciado. Números: %s | contas Ads: %s", config.NUMEROS, list(config.CONTAS_ADS))
    tarefa, tarefa_meta = asyncio.create_task(conferir_ads()), asyncio.create_task(conferir_meta())
    yield
    tarefa.cancel()
    tarefa_meta.cancel()
    agenda.shutdown()


app = FastAPI(title="Agente de Tráfego", lifespan=lifespan)
app.include_router(marketing_web.rota)
app.include_router(conexao_wa.rota)


@app.get("/")
async def raiz():
    n = db.rows("SELECT count(*) n FROM mensagens")[0]["n"]
    return {"ok": True, "mensagens_lidas": n, "gerente": "ligado"}


@app.get("/webhook")
async def verificar(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == config.WA_VERIFY_TOKEN and config.WA_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403, "token inválido")


@app.post("/webhook")
async def receber(request: Request):
    corpo = await request.body()
    if not whatsapp_in.assinatura_valida(corpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "assinatura inválida")
    novas = sum(db.salvar_mensagem(m) for m in whatsapp_in.extrair(await request.json()))
    if novas:
        log.info("%s mensagens novas guardadas", novas)
    return {"ok": True}


_trava_espiao = asyncio.Lock()


async def espiao_rodada():
    if pausado():
        return
    if _trava_espiao.locked():
        return
    async with _trava_espiao:
        try:
            await asyncio.to_thread(espiao.rodada)
        except Exception:
            log.exception("falha no espião")


async def vendedor_responder():
    if pausado():
        return
    try:
        await asyncio.to_thread(vendedor.responder_clientes)
    except Exception:
        log.exception("falha no vendedor (respostas)")


async def vendedor_estudo():
    try:
        await asyncio.to_thread(vendedor.estudar_estilo)
    except Exception:
        log.exception("falha no estudo do vendedor")


async def vendedor_contatos():
    if pausado():
        return
    try:
        n = await asyncio.to_thread(vendedor.primeiros_contatos)
        log.info("vendedor: %s contatos novos", n)
    except Exception:
        log.exception("falha no vendedor (contatos)")


async def ler_emails_do_dono():
    try:
        novas = await asyncio.to_thread(caixa_email.buscar)
    except Exception:
        log.exception("erro ao ler e-mails do dono")
        return
    for de, assunto, texto in novas:
        log.info("resposta do dono por e-mail (%s)", de)
        await asyncio.to_thread(equipe.responder_dono, texto, f"e-mail de {de}")


def _senha_ok(senha) -> bool:
    return bool(config.WA_VERIFY_TOKEN) and senha == config.WA_VERIFY_TOKEN


PAGINA_FALAR = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Falar com o gerente</title></head><body style="font-family:Arial;max-width:720px;margin:20px auto;padding:0 12px;color:#222">
<h2>Falar com o gerente dos agentes</h2>{aviso}
<form method="post"><input type="hidden" name="senha" value="{senha}">
<textarea name="texto" rows="5" style="width:100%;font-size:16px;padding:8px" placeholder="Ex.: pausa todas as campanhas até dia 04/01"></textarea>
<button style="margin-top:8px;font-size:16px;padding:10px 18px;background:#1f6feb;color:#fff;border:0;border-radius:6px">Enviar</button></form>
<p style="color:#57606a;font-size:13px">O gerente responde em 1 ou 2 minutos, aqui e por e-mail.</p>
<h3>Conversa (últimas 30 h)</h3><div style="font-size:14px;white-space:pre-wrap;background:#f6f8fa;padding:10px;border-radius:6px">{conversa}</div>
</body></html>"""


@app.get("/falar", response_class=HTMLResponse)
async def falar_pagina(request: Request):
    senha = request.query_params.get("senha", "")
    if not _senha_ok(senha):
        raise HTTPException(403, "senha inválida")
    import html as _h
    return PAGINA_FALAR.format(aviso="", senha=_h.escape(senha), conversa=_h.escape(equipe.historico(30, 40)))


@app.post("/falar", response_class=HTMLResponse)
async def falar_enviar(request: Request):
    import html as _h
    from urllib.parse import parse_qs
    dados = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
    senha, texto = dados.get("senha", ""), (dados.get("texto") or "").strip()
    if not _senha_ok(senha):
        raise HTTPException(403, "senha inválida")
    if texto:
        asyncio.create_task(asyncio.to_thread(equipe.responder_dono, texto[:3000], "site"))
    aviso = "<p style='background:#e3f1e3;padding:8px;border-radius:6px'>Recebido. O gerente está respondendo; atualize a página em 1 ou 2 minutos.</p>"
    return PAGINA_FALAR.format(aviso=aviso if texto else "", senha=_h.escape(senha), conversa=_h.escape(equipe.historico(30, 40)))


@app.post("/gerente-agora")
async def gerente_agora(request: Request):
    """Dispara uma rodada do gerente na hora (mesma senha do webhook)."""
    if request.query_params.get("senha") != config.WA_VERIFY_TOKEN or not config.WA_VERIFY_TOKEN:
        raise HTTPException(403, "senha inválida")
    asyncio.create_task(gerente_rodada())
    return {"ok": True, "status": "gerente rodando; a conversa chega por e-mail se houver novidade"}


@app.post("/rodar-agora")
async def rodar_agora(request: Request):
    """Dispara o relatório na hora (protegido pela mesma senha do webhook)."""
    if request.query_params.get("senha") != config.WA_VERIFY_TOKEN or not config.WA_VERIFY_TOKEN:
        raise HTTPException(403, "senha inválida")
    asyncio.create_task(rodar_relatorio())
    return {"ok": True, "status": "rodando; o e-mail chega em alguns minutos"}


PRIVACIDADE = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Privacidade – Agente de Tráfego</title></head>
<body style="font-family:Arial;max-width:760px;margin:40px auto;line-height:1.5">
<h1>Política de Privacidade – Agente de Tráfego (Grupo MN)</h1>
<p>Ferramenta interna do Grupo MN (R H Marchesini Neves Materiais de Construção e G NUNES Areia Pedra &amp; Transportes) que lê as
conversas dos WhatsApps comerciais das empresas e os resultados de anúncios, para medir de onde vêm os clientes e melhorar a
publicidade, e que publica conteúdo próprio na Página do Facebook e no Instagram da MN Material de Construção, com aprovação do
responsável. Não envia mensagens, não vende dados e não usa os dados para outra finalidade. Os dados ficam em servidor
protegido e são processados pela Meta, Google, Anthropic e Railway apenas para o funcionamento do serviço.
Pedidos de acesso ou exclusão (LGPD): areiaepedrametro@hotmail.com.</p></body></html>"""


@app.get("/privacidade", response_class=HTMLResponse)
async def privacidade():
    return PRIVACIDADE
