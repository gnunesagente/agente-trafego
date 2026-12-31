"""O gestor: monta o contexto do dia, deixa o Claude analisar/agir com ferramentas e devolve o relatório."""
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic

from . import ads, config, db, meta_ads

log = logging.getLogger("agent")
PROMPT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")
EMPRESAS = ["RENAN", "GNUNES"]
MAX_TOKENS = 16000   # inclui o raciocínio do modelo; com 4000 o relatório podia sair vazio
_cli, _modelo = None, None


def client():
    global _cli
    if _cli is None:
        _cli = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _cli


def modelo() -> str:
    global _modelo
    if _modelo:
        return _modelo
    try:
        ids = [m.id for m in client().models.list(limit=100)]
        _modelo = config.CLAUDE_MODEL if config.CLAUDE_MODEL in ids else next((i for i in ids if "sonnet" in i), ids[0])
    except Exception as e:
        log.warning("não listei modelos (%s)", e)
        return config.CLAUDE_MODEL
    return _modelo


_emp = {"type": "string", "enum": EMPRESAS}
TOOLS = [
    {"name": "ads_desempenho", "description": "Resultados das campanhas do Google Ads (custo, cliques, conversões, verba diária).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "periodo": {"type": "string", "enum": ["YESTERDAY", "LAST_7_DAYS", "LAST_30_DAYS", "TODAY"]}}, "required": ["empresa"]}},
    {"name": "ads_termos_pesquisa", "description": "O que as pessoas pesquisaram e clicaram (termos de pesquisa) com custo e conversões.",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "periodo": {"type": "string", "enum": ["LAST_7_DAYS", "LAST_30_DAYS"]}}, "required": ["empresa"]}},
    {"name": "ads_palavras_chave", "description": "Palavras-chave com custo e conversões (para achar as que só gastam).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp}, "required": ["empresa"]}},
    {"name": "ads_horarios", "description": "Custo e conversões por dia da semana e hora (últimos 30 dias).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp}, "required": ["empresa"]}},
    {"name": "ads_negativar_termo", "description": "Adiciona palavra-chave NEGATIVA numa campanha (para de aparecer nessa pesquisa).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "campanha_id": {"type": "integer"}, "termo": {"type": "string"},
                      "correspondencia": {"type": "string", "enum": ["PHRASE", "EXACT", "BROAD"]}, "motivo": {"type": "string"}},
                      "required": ["empresa", "campanha_id", "termo", "motivo"]}},
    {"name": "ads_adicionar_palavra", "description": "Adiciona palavra-chave num grupo de anúncios (termo que converteu).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "grupo_id": {"type": "integer"}, "palavra": {"type": "string"},
                      "correspondencia": {"type": "string", "enum": ["PHRASE", "EXACT"]}, "motivo": {"type": "string"}},
                      "required": ["empresa", "grupo_id", "palavra", "motivo"]}},
    {"name": "ads_pausar_palavra", "description": "Pausa uma palavra-chave que só gasta.",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "grupo_id": {"type": "integer"}, "criterio_id": {"type": "integer"}, "motivo": {"type": "string"}},
                      "required": ["empresa", "grupo_id", "criterio_id", "motivo"]}},
    {"name": "ads_alterar_verba", "description": "Muda a verba diária (R$) de uma campanha. Travas: até +20%/dia e teto da conta.",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "campanha_id": {"type": "integer"}, "nova_verba": {"type": "number"}, "motivo": {"type": "string"}},
                      "required": ["empresa", "campanha_id", "nova_verba", "motivo"]}},
    {"name": "meta_desempenho", "description": "Resultados do Facebook/Instagram Ads (se a conta estiver configurada).",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "periodo": {"type": "string", "enum": ["yesterday", "last_7d", "last_30d"]}}, "required": ["empresa"]}},
    {"name": "whatsapp_conversa", "description": "Lê a conversa completa (últimos 30 dias) com um cliente de uma empresa.",
     "input_schema": {"type": "object", "properties": {"empresa": _emp, "contato": {"type": "string"}}, "required": ["empresa", "contato"]}},
    {"name": "salvar_aprendizado", "description": "Guarda um aprendizado curto e prático para os próximos dias.",
     "input_schema": {"type": "object", "properties": {"tema": {"type": "string"}, "texto": {"type": "string"}}, "required": ["tema", "texto"]}},
]
WEB_SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 6}


def agora():
    return datetime.now(ZoneInfo(config.TZ))


def executar(nome: str, a: dict):
    try:
        e = (a.get("empresa") or "").upper()
        if nome.startswith("ads_") and not ads.disponivel():
            return {"erro": "Google Ads ainda não está ligado (falta configurar a conta de serviço)."}
        if nome == "ads_desempenho":
            return ads.desempenho(e, a.get("periodo") or "LAST_7_DAYS")
        if nome == "ads_termos_pesquisa":
            return ads.termos_pesquisa(e, a.get("periodo") or "LAST_7_DAYS")
        if nome == "ads_palavras_chave":
            return ads.palavras_chave(e)
        if nome == "ads_horarios":
            return ads.por_hora_e_dia(e)
        if nome == "ads_negativar_termo":
            return ads.negativar_termo(e, a["campanha_id"], a["termo"], a.get("correspondencia") or "PHRASE") | {"motivo": a.get("motivo")}
        if nome == "ads_adicionar_palavra":
            return ads.adicionar_palavra(e, a["grupo_id"], a["palavra"], a.get("correspondencia") or "PHRASE") | {"motivo": a.get("motivo")}
        if nome == "ads_pausar_palavra":
            return ads.pausar_palavra(e, a["grupo_id"], a["criterio_id"]) | {"motivo": a.get("motivo")}
        if nome == "ads_alterar_verba":
            return ads.alterar_verba(e, a["campanha_id"], a["nova_verba"]) | {"motivo": a.get("motivo")}
        if nome == "meta_desempenho":
            if not meta_ads.disponivel():
                return {"erro": "Facebook/Instagram Ads ainda não configurado."}
            return meta_ads.desempenho(e, a.get("periodo") or "last_7d")
        if nome == "whatsapp_conversa":
            desde = (agora() - timedelta(days=30)).strftime("%Y-%m-%d")
            return db.rows("SELECT quando, direcao, texto, referral FROM mensagens WHERE empresa=? AND contato=? AND quando>=? ORDER BY quando LIMIT 300",
                           (e, a["contato"], desde))
        if nome == "salvar_aprendizado":
            db.execute("INSERT INTO aprendizados (data, tema, texto) VALUES (?,?,?)", (agora().strftime("%Y-%m-%d"), a["tema"], a["texto"]))
            return {"ok": True}
    except PermissionError as ex:
        return {"recusado_pela_trava": str(ex)}
    except Exception as ex:
        log.exception("ferramenta %s", nome)
        return {"erro": str(ex)[:500]}
    return {"erro": "ferramenta desconhecida"}


def resumo_whatsapp(dia: str, limite_chars: int = 28000) -> str:
    """Conversas de um dia, agrupadas por empresa e cliente (marca quem é cliente novo e quem veio de anúncio)."""
    partes = []
    for e in EMPRESAS:
        contatos = db.rows("SELECT contato, max(nome) nome FROM mensagens WHERE empresa=? AND substr(quando,1,10)=? GROUP BY contato", (e, dia))
        if not contatos:
            partes.append(f"## {e}: nenhuma conversa recebida neste dia (ou WhatsApp ainda não ligado).")
            continue
        partes.append(f"## {e}: {len(contatos)} conversas")
        for c in contatos:
            primeiro = db.rows("SELECT min(quando) q FROM mensagens WHERE empresa=? AND contato=?", (e, c["contato"]))[0]["q"]
            novo = primeiro[:10] == dia
            msgs = db.rows("SELECT quando, direcao, texto, referral FROM mensagens WHERE empresa=? AND contato=? AND substr(quando,1,10)=? ORDER BY quando",
                           (e, c["contato"], dia))
            anuncio = next((json.loads(m["referral"]) for m in msgs if m["referral"]), None)
            cab = f"### {c['nome'] or ''} +{c['contato']} {'(CLIENTE NOVO)' if novo else '(já conversava antes)'}"
            if anuncio:
                cab += f" [VEIO DE ANÚNCIO: {anuncio.get('source_type')} {anuncio.get('headline') or anuncio.get('body') or ''}]"
            linhas = [cab] + [f"{m['quando'][11:]} {'C' if m['direcao']=='cliente' else 'E'}: {(m['texto'] or '')[:300]}" for m in msgs[-25:]]
            partes.append("\n".join(linhas))
    txt = "\n\n".join(partes)
    return txt[:limite_chars] + ("\n[...cortado]" if len(txt) > limite_chars else "")


def rodar_dia(extra: str = "") -> str:
    hoje = agora().strftime("%Y-%m-%d")
    ontem = (agora() - timedelta(days=1)).strftime("%Y-%m-%d")
    aprend = db.rows("SELECT data, tema, texto FROM aprendizados ORDER BY id DESC LIMIT 60")
    contexto = (f"Hoje é {hoje} ({agora():%A}). Analise o dia de ontem ({ontem}) e os últimos 7 dias.\n"
                f"Google Ads ligado: {'sim' if ads.disponivel() else 'NÃO (ainda falta configurar)'}; "
                + ("MODO SÓ LEITURA: não use as ferramentas que alteram campanhas; escreva as mudanças como sugestões. "
                   if config.GADS_SOMENTE_LEITURA else "")
                + f"Facebook Ads ligado: {'sim' if meta_ads.disponivel() else 'não'}.\n\n"
                "# Aprendizados anteriores\n" + ("\n".join(f"- {a['data']} [{a['tema']}] {a['texto']}" for a in reversed(aprend)) or "(nenhum ainda)")
                + "\n\n# Posts do marketing (Seu Tonico)\n" + (extra or "(nada ainda)")
                + "\n\n# WhatsApp de ontem\n" + resumo_whatsapp(ontem))
    msgs = [{"role": "user", "content": contexto}]
    texto_final = ""
    for _ in range(30):
        resp = client().messages.create(model=modelo(), max_tokens=MAX_TOKENS, system=PROMPT, tools=TOOLS + [WEB_SEARCH], messages=msgs)
        msgs.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})
        texto_final = "".join(b.text for b in resp.content if b.type == "text").strip() or texto_final
        if resp.stop_reason == "pause_turn":      # pesquisa na internet longa: continua
            continue
        if resp.stop_reason != "tool_use":
            break
        resultados = []
        for b in resp.content:
            if b.type == "tool_use":
                r = executar(b.name, b.input or {})
                log.info("tool %s %s -> %s", b.name, json.dumps(b.input, ensure_ascii=False)[:200], json.dumps(r, ensure_ascii=False, default=str)[:300])
                resultados.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(r, ensure_ascii=False, default=str)[:30000]})
        msgs.append({"role": "user", "content": resultados})
    if not texto_final:
        raise RuntimeError(f"o relatório saiu vazio (motivo: {resp.stop_reason})")
    db.execute("INSERT INTO relatorios (data, texto) VALUES (?,?)", (hoje, texto_final))
    return texto_final
