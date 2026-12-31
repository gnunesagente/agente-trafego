"""Servidor do Agente de Tráfego: recebe (só lê) as conversas dos dois WhatsApps e roda a análise diária."""
import asyncio
import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import ads, agent, conexao_wa, config, db, email_envio, equipe, gerente, marketing, marketing_web, postagem, whatsapp_in

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)      # não registrar endereços completos das chamadas
log = logging.getLogger("main")
agenda = AsyncIOScheduler(timezone=config.TZ)
_rodando = asyncio.Lock()


async def rodar_relatorio():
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
    try:
        n = await asyncio.to_thread(marketing.buscar_ideias)
        log.info("marketing: %s ideias enviadas", n)
    except Exception:
        log.exception("falha no agente de tendências")
        await asyncio.to_thread(email_envio.enviar, "Seu Tonico: as ideias desta semana falharam", "Veja o registro no Railway.")


async def produzir_marketing():
    try:
        await asyncio.to_thread(marketing.produzir_pendentes)
    except Exception:
        log.exception("falha no agente de criação")


async def gerente_ronda():
    laco = asyncio.get_running_loop()
    refazer = lambda: asyncio.run_coroutine_threadsafe(rodar_relatorio(), laco).result(timeout=1200)
    try:
        await asyncio.to_thread(gerente.ronda, refazer)
    except Exception:
        log.exception("falha na ronda do gerente")


async def gerente_estudo():
    try:
        await asyncio.to_thread(gerente.estudar)
    except Exception:
        log.exception("falha no estudo do gerente")


async def post_do_dia():
    try:
        await asyncio.to_thread(marketing.post_do_dia)
    except Exception:
        log.exception("falha no post do dia")


_rodada_trava = asyncio.Lock()


async def gerente_rodada():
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
