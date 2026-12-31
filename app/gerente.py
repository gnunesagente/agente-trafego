"""Agente GERENTE: confere os outros agentes a cada 30 minutos, refaz o que falhou e cobra o que está parado.
As conferências são por regra (sem IA), então ficar 24 horas ligado não gasta crédito."""
import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from . import ads, config, db, email_envio, gemini, marketing

log = logging.getLogger("gerente")
SCHEMA = "CREATE TABLE IF NOT EXISTS ger_avisos (chave TEXT, data TEXT, PRIMARY KEY (chave, data));"


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


def agora():
    return datetime.now(ZoneInfo(config.TZ))


def _primeira_vez(chave: str, dia: str) -> bool:
    """Marca o aviso; devolve False se já foi dado neste dia."""
    with db.conn() as c:
        return c.execute("INSERT OR IGNORE INTO ger_avisos (chave, data) VALUES (?,?)", (chave, dia)).rowcount == 1


def _titulo(r):
    return json.loads(r["dados"]).get("titulo", "")[:80]


def relatorio_ok(dia: str) -> bool:
    return bool(db.rows("SELECT 1 FROM relatorios WHERE data=? AND enviado=1", (dia,)))


def _relatorio_atrasado(t) -> bool:
    limite = t.replace(hour=config.HORA_RELATORIO, minute=config.MINUTO_RELATORIO, second=0, microsecond=0) + timedelta(minutes=30)
    return t >= limite and not relatorio_ok(t.strftime("%Y-%m-%d"))


def _financeiro_no_ar() -> bool:
    for _ in range(2):
        try:
            if httpx.get(config.URL_FINANCEIRO, timeout=20).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
    return False


def conferir(t=None) -> dict:
    """Situação de tudo: problemas (dos agentes) e pendências (do dono)."""
    t = t or agora()
    dia, problemas, pendencias, ok = t.strftime("%Y-%m-%d"), [], [], []

    if _relatorio_atrasado(t):
        problemas.append(("relatorio", "O relatório de anúncios de hoje não saiu."))
    elif relatorio_ok(dia):
        ok.append("Anúncios: relatório de hoje enviado.")

    acesso = ads.testar_acesso() if ads.disponivel() else {}
    ruins = [e for e, r in acesso.items() if not r.startswith("OK")]
    if ruins or not acesso:
        problemas.append(("google_ads", "Sem acesso ao Google Ads: " + (", ".join(ruins) or "não configurado") + "."))
    else:
        ok.append("Google Ads: acesso certo nas contas " + ", ".join(acesso) + ".")

    if config.URL_FINANCEIRO:
        if _financeiro_no_ar():
            ok.append("Financeiro: programa no ar.")
        else:
            problemas.append(("financeiro", "O agente financeiro está fora do ar."))

    if config.MK_ATIVO:
        ult = db.rows("SELECT max(data) d FROM mk_ideias")[0]["d"]
        if not ult or ult < (t - timedelta(days=8)).strftime("%Y-%m-%d"):
            problemas.append(("tendencias", "O agente de tendências está há mais de uma semana sem ideia nova."))
        else:
            ok.append(f"Tendências: últimas ideias em {ult[8:]}/{ult[5:7]}.")
        corte = (t - timedelta(days=14)).strftime("%Y-%m-%d")
        esperando = db.rows("SELECT token, dados FROM mk_ideias WHERE status='pendente' AND data<? AND data>=? ORDER BY id", (dia, corte))
        if esperando:
            pendencias.append(("aprovar", f"{len(esperando)} ideia(s) de vídeo esperando você aprovar ou recusar.",
                               [(_titulo(r), marketing._link(f"ideia/{r['token']}")) for r in esperando[:5]]))
        for r in db.rows("SELECT id, token, dados, erro FROM mk_ideias WHERE status='erro' AND data>=?", (corte,)):
            problemas.append((f"video_{r['id']}", f"O vídeo “{_titulo(r)}” não foi produzido: {r['erro']}"))
        if not gemini.disponivel():
            fila = db.rows("SELECT count(*) n FROM mk_ideias WHERE status='aprovada'")[0]["n"]
            pendencias.append(("google_ia", f"Pagar o Google AI e colar a chave no Railway, para ligar os vídeos ({fila} na fila).", []))
        elif not marketing.personagem():
            if marketing._cfg("opcoes_personagem"):
                pendencias.append(("personagem", "Escolher o rosto do Seu Tonico (e-mail “Escolha o rosto do Seu Tonico”).", []))

    if not config.NUMEROS:
        pendencias.append(("whatsapp", "Ligar os WhatsApps da Renan e da G NUNES ao agente, para saber quem virou cliente.", []))
    for linha in config.LEMBRETES:
        data, _, texto = linha.partition("|")
        if data.strip() and data.strip() <= dia:
            pendencias.append(("lembrete_" + data.strip(), texto.strip(), []))
    return {"problemas": problemas, "pendencias": pendencias, "ok": ok}


def ronda(refazer_relatorio=None, t=None):
    """A cada 30 min: refaz o que dá e avisa problema novo (uma vez por dia cada). De madrugada fica quieto."""
    t = t or agora()
    if not 7 <= t.hour < 21:
        return
    dia = t.strftime("%Y-%m-%d")
    if refazer_relatorio and _relatorio_atrasado(t) and _primeira_vez("refez_relatorio", dia):
        log.info("gerente: refazendo o relatório de hoje")
        refazer_relatorio()
    novos = [p[1] for p in conferir(t)["problemas"] if _primeira_vez("prob_" + p[0], dia)]
    if novos:
        email_envio.enviar("Gerente: precisa de atenção", "Encontrei problema nos agentes:\n\n- " + "\n- ".join(novos))
    log.info("gerente: ronda feita, %s problema(s) novo(s)", len(novos))


def cobranca(t=None):
    """Resumo do dia, com o que está parado e de quem depende."""
    s = conferir(t)
    linhas = ["DEPENDE DE VOCÊ"]
    for _, texto, links in s["pendencias"]:
        linhas.append("- " + texto)
        linhas += [f"    {a}: {b}" for a, b in links]
    if not s["pendencias"]:
        linhas.append("- Nada. Está tudo em dia.")
    linhas += ["", "PROBLEMAS NOS AGENTES"] + (["- " + p[1] for p in s["problemas"]] or ["- Nenhum."])
    linhas += ["", "FUNCIONANDO"] + ["- " + o for o in s["ok"]]
    n = len(s["pendencias"])
    return email_envio.enviar(f"Gerente: {n} coisa(s) esperando você" if n else "Gerente: tudo em dia", "\n".join(linhas))
