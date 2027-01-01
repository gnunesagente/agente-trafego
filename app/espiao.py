"""ESPIÃO: pesquisa na internet, o tempo todo, na região que o Grupo MN atende.
1) Concorrência: o que os depósitos/areais da região estão fazendo (anúncio, post, oferta, preço) -> ideias para o marketing.
2) Clientes: construtoras, obras e empreiteiros, principalmente perto do pátio -> lista de leads para o vendedor.
Só junta dado PÚBLICO de empresa (site, telefone comercial, Instagram comercial, CNPJ). Nada de dado pessoal de pessoa física."""
import json
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import agent, config, db

log = logging.getLogger("espiao")

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    criado_em TEXT, nome TEXT, tipo TEXT, endereco TEXT, bairro TEXT, telefone TEXT, whatsapp TEXT, email TEXT,
    site TEXT, instagram TEXT, cnpj TEXT, fonte TEXT, motivo TEXT, prioridade INTEGER DEFAULT 2,
    status TEXT DEFAULT 'novo',          -- novo | contatado | respondeu | cliente | descartado
    empresa TEXT,                        -- RENAN | GNUNES: quem atende este cliente (uma empresa só por cliente)
    ultimo_contato TEXT, notas TEXT, chave TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS concorrencia (
    id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, concorrente TEXT, o_que_faz TEXT, fonte TEXT, ideia TEXT
);
"""

PATIO = "Rua Orlando Marchetti, 172 – Vila Palmeiras / Limão, Zona Norte de São Paulo"
BAIRROS_PERTO = ("Limão, Freguesia do Ó, Casa Verde, Vila Palmeiras, Brasilândia, Pirituba, Lapa, Vila Leopoldina, Barra Funda, "
                 "Santana, Mandaqui, Cachoeirinha, Perdizes, Pompeia, Água Branca, Jaraguá, Bom Retiro")

PROMPT = f"""Você é o ESPIÃO do Grupo MN (Renan Material de Construção e G NUNES Areia Pedra & Transportes), São Paulo.
Pátio: {PATIO}. Entregamos SÓ no centro expandido de SP. Prioridade máxima: perto do pátio ({BAIRROS_PERTO}).
Vendemos areia, pedra, pedrisco, pó de pedra, bica, rachão, BGS, cimento, bloco, tijolo, ferro, argamassa (granel e saco).

Seu trabalho nesta rodada (use web_search várias vezes, com buscas diferentes das rodadas anteriores):
A) CLIENTES (o mais importante): ache empresas que compram esse material na nossa região:
   construtoras, incorporadoras com obra/lançamento em andamento, empreiteiros, reformadoras, paisagismo/pavimentação,
   condomínios e escolas com obra, prefeitura/subprefeitura (licitação aberta), lojas pequenas de material que revendem.
   Fontes boas: Google Maps/listas de empresas, sites das construtoras ("lançamento", "obra", "em construção" + bairro),
   notícias de obra, placas de alvará citadas na internet, Instagram comercial, diários oficiais/licitações.
   Para cada um chame `salvar_lead` (com `abordagem`: o gancho para o vendedor) com o que achou de PÚBLICO e COMERCIAL (telefone/WhatsApp da empresa, site, e-mail
   comercial, endereço da obra). NUNCA salve dado pessoal de pessoa física (CPF, celular particular de morador).
   Prioridade 1 = obra/empresa a até ~5 km do pátio; 2 = resto do centro expandido; não salve fora do centro expandido.
B) CONCORRÊNCIA: veja o que os depósitos, areais e lojas de material da região estão fazendo (anúncio no Google,
   post no Instagram/Facebook, promoção, preço anunciado, frete grátis, prazo de entrega, avaliação no Google).
   Para cada coisa útil chame `salvar_concorrencia` e, se der ideia de post para nós, `ideia_para_marketing`
   (diga qual concorrente fez, o que fez e como o Seu Tonico pode fazer melhor). Só post orgânico/Facebook/Instagram:
   nada de anúncio com foto/vídeo no Google Ads (regra do dono).
C) VENDEDOR: quando achar um cliente muito bom (obra grande começando, construtora perto do pátio), diga no fim para o
   vendedor o porquê e o gancho. Você é o agente MAIS IMPORTANTE da equipe: sem cliente novo não tem venda.
Não repita o que já está na lista abaixo. Não invente telefone nem obra: só o que a fonte mostra, e diga a fonte.
No fim, escreva 3 a 6 linhas para a equipe: quantos clientes novos, os melhores (por quê) e o que a concorrência está fazendo."""

TOOLS = [
    {"name": "salvar_lead", "description": "Guarda um cliente em potencial (empresa/obra) para o vendedor.",
     "input_schema": {"type": "object", "properties": {
         "nome": {"type": "string"}, "tipo": {"type": "string", "description": "construtora, obra, empreiteiro, condomínio, loja, prefeitura..."},
         "endereco": {"type": "string"}, "bairro": {"type": "string"}, "telefone": {"type": "string"},
         "whatsapp": {"type": "string"}, "email": {"type": "string"}, "site": {"type": "string"}, "instagram": {"type": "string"},
         "cnpj": {"type": "string"}, "fonte": {"type": "string", "description": "link de onde veio"},
         "motivo": {"type": "string", "description": "por que é bom cliente (obra grande, perto do pátio...)"},
         "abordagem": {"type": "string", "description": "como o vendedor deve chegar nesse cliente: o que ele precisa, a dor, o gancho (ex.: obra começando fundação, vai precisar de pedra 1 e areia)"},
         "prioridade": {"type": "integer", "enum": [1, 2]}}, "required": ["nome", "fonte", "motivo", "prioridade"]}},
    {"name": "salvar_concorrencia", "description": "Guarda o que um concorrente está fazendo.",
     "input_schema": {"type": "object", "properties": {"concorrente": {"type": "string"}, "o_que_faz": {"type": "string"},
                                                       "fonte": {"type": "string"}}, "required": ["concorrente", "o_que_faz"]}},
    {"name": "ideia_para_marketing", "description": "Passa uma ideia de post para o marketing (Seu Tonico), baseada no concorrente.",
     "input_schema": {"type": "object", "properties": {"ideia": {"type": "string"}}, "required": ["ideia"]}},
]


ESTAGIOS = ["novo", "qualificado", "contatado", "respondeu", "orcamento", "negociacao", "cliente", "perdido", "descartado"]


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(leads)")}
        for col in ("abordagem TEXT", "proximo_passo TEXT", "proximo_em TEXT", "valor_estimado TEXT"):
            if col.split()[0] not in cols:
                c.execute(f"ALTER TABLE leads ADD COLUMN {col}")


def agora():
    return datetime.now(ZoneInfo(config.TZ))


def _so_digitos(t):
    d = re.sub(r"\D", "", t or "")
    if d and not d.startswith("55") and len(d) in (10, 11):
        d = "55" + d
    return d


def _chave(a) -> str:
    tel = _so_digitos(a.get("whatsapp") or a.get("telefone"))
    return tel or re.sub(r"\W+", "", (a.get("nome") or "").lower())[:60]


def salvar_lead(a: dict) -> dict:
    chave = _chave(a)
    if not chave:
        return {"erro": "sem nome nem telefone"}
    if db.rows("SELECT 1 FROM leads WHERE chave=?", (chave,)):
        return {"ja_existe": True}
    db.execute("""INSERT INTO leads (criado_em, nome, tipo, endereco, bairro, telefone, whatsapp, email, site, instagram, cnpj,
                  fonte, motivo, prioridade, chave, abordagem) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (agora().strftime("%Y-%m-%d %H:%M"), a.get("nome"), a.get("tipo"), a.get("endereco"), a.get("bairro"),
                a.get("telefone"), _so_digitos(a.get("whatsapp")) or None, a.get("email"), a.get("site"), a.get("instagram"),
                a.get("cnpj"), a.get("fonte"), a.get("motivo"), int(a.get("prioridade") or 2), chave, a.get("abordagem")))
    return {"ok": True}


def resumo_leads(limite: int = 40) -> str:
    rs = db.rows("SELECT nome, tipo, bairro, telefone, whatsapp, status, empresa, prioridade FROM leads ORDER BY id DESC LIMIT ?", (limite,))
    tot = db.rows("SELECT status, count(*) n FROM leads GROUP BY status")
    return ("Total: " + (", ".join(f"{r['status']} {r['n']}" for r in tot) or "0") + "\n"
            + "\n".join(f"- [{r['prioridade']}] {r['nome']} ({r['tipo'] or '-'}, {r['bairro'] or '-'}) tel {r['whatsapp'] or r['telefone'] or '-'}"
                        f" · {r['status']}{' · ' + r['empresa'] if r['empresa'] else ''}" for r in rs))


def resumo_concorrencia(limite: int = 25) -> str:
    rs = db.rows("SELECT data, concorrente, o_que_faz FROM concorrencia ORDER BY id DESC LIMIT ?", (limite,))
    return "\n".join(f"- {r['data']} {r['concorrente']}: {r['o_que_faz'][:200]}" for r in rs) or "(nada ainda)"


def rodada(rid: str | None = None) -> str:
    """Uma rodada do espião. Fala com a equipe pela conversa (o dono vê no e-mail)."""
    from . import equipe          # evita import circular
    rid = rid or agora().strftime("%Y-%m-%d %H:%M") + " espião"
    antes = db.rows("SELECT count(*) n FROM leads")[0]["n"]
    ideias = []

    def ex(nome, a):
        if nome == "salvar_lead":
            return salvar_lead(a)
        if nome == "salvar_concorrencia":
            db.execute("INSERT INTO concorrencia (data, concorrente, o_que_faz, fonte) VALUES (?,?,?,?)",
                       (agora().strftime("%Y-%m-%d"), a.get("concorrente"), a.get("o_que_faz"), a.get("fonte")))
            return {"ok": True}
        if nome == "ideia_para_marketing":
            ideias.append(a["ideia"])
            equipe.dizer("espiao", "marketing", a["ideia"], rid)
            return {"ok": True}
        return {"erro": "ferramenta desconhecida"}

    ctx = (f"Agora: {agora():%Y-%m-%d %H:%M}.\n\n# Clientes já na lista (não repita)\n{resumo_leads(80)}"
           f"\n\n# Concorrência já anotada\n{resumo_concorrencia()}")
    fim = equipe._loop(PROMPT, ctx, TOOLS, ex, passos=14, web=True)
    novos = db.rows("SELECT count(*) n FROM leads")[0]["n"] - antes
    if fim:
        equipe.dizer("espiao", "todos", fim, rid)
    if novos or ideias or fim:
        equipe.enviar_rodada(rid)
    log.info("espião: %s clientes novos, %s ideias", novos, len(ideias))
    return fim


def rodada_com_foco(foco: str, rid: str) -> str:
    global PROMPT
    base = PROMPT
    try:
        if foco:
            PROMPT = base + f"\n\nFOCO DESTA RODADA (pedido do gerente): {foco}"
        return rodada(rid) or "feito"
    finally:
        PROMPT = base


def funil() -> str:
    init()
    cont = {r["status"]: r["n"] for r in db.rows("SELECT status, count(*) n FROM leads GROUP BY status")}
    linha = " → ".join(f"{e} {cont.get(e, 0)}" for e in ESTAGIOS)
    prox = db.rows("SELECT nome, status, proximo_passo, proximo_em FROM leads WHERE proximo_passo IS NOT NULL AND status NOT IN ('cliente','perdido','descartado') ORDER BY proximo_em LIMIT 15")
    return "Funil: " + linha + ("\nPróximos passos:\n" + "\n".join(f"- {r['proximo_em'] or '?'} {r['nome']} ({r['status']}): {r['proximo_passo']}" for r in prox) if prox else "")


def atualizar_lead(a: dict) -> dict:
    """Usado pelo gerente/vendedor: muda estágio, anota próximo passo e abordagem. Procura pelo nome (parte do nome serve)."""
    init()
    r = db.rows("SELECT id FROM leads WHERE nome LIKE ? ORDER BY id DESC LIMIT 1", (f"%{a.get('nome', '')}%",)) if a.get("nome") else []
    if not r:
        return {"erro": "cliente não achado pelo nome"}
    campos, vals = [], []
    for k in ("status", "abordagem", "proximo_passo", "proximo_em", "valor_estimado"):
        if a.get(k):
            if k == "status" and a[k] not in ESTAGIOS:
                return {"erro": f"estágio inválido; use {ESTAGIOS}"}
            campos.append(f"{k}=?"); vals.append(a[k])
    if a.get("nota"):
        campos.append("notas=coalesce(notas,'')||?"); vals.append(f" | {agora():%d/%m} {a['nota']}")
    if not campos:
        return {"erro": "nada para mudar"}
    db.execute(f"UPDATE leads SET {', '.join(campos)} WHERE id=?", (*vals, r[0]["id"]))
    return {"ok": True}
