"""VENDEDOR: chama os clientes que o espião achou e conversa sozinho com quem responder, pelos WhatsApps da Renan e da G NUNES.
Regras:
- cada cliente é atendido por UMA empresa só (a mesma do primeiro contato); as duas empresas não mandam orçamento
  para o mesmo cliente (o vendedor reparte os clientes entre as duas, não simula concorrência);
- primeiro contato só com modelo de mensagem aprovado pela Meta (regra do WhatsApp); depois que o cliente responde,
  conversa livre por 24 h;
- limite de contatos novos por dia por número (para o WhatsApp não bloquear);
- preço só da tabela; sem preço, diz que manda o orçamento e avisa o dono."""
import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from . import agent, config, db, espiao

log = logging.getLogger("vendedor")
GRAPH = "https://graph.facebook.com/v23.0"

SCHEMA = """
CREATE TABLE IF NOT EXISTS vend_precos (produto TEXT PRIMARY KEY, empresa TEXT, preco TEXT, obs TEXT);
CREATE TABLE IF NOT EXISTS vend_respondidas (msg_id INTEGER PRIMARY KEY);
"""

PROMPT = """Você é o VENDEDOR do Grupo MN no WhatsApp ({empresa_nome}). Atende construtoras, obras e empreiteiros.
Fale como um bom vendedor de depósito: educado, direto, frases curtas, português do Brasil, sem emoji demais.
Você nunca diz que é outra pessoa: é o vendedor da empresa.

# Seu jeito de vender (método estudado — aplique, sem citar nomes ao cliente)
{estilo}

# O que a equipe sabe deste cliente (espião/marketing)
{contexto}
Objetivo: entender o que a obra precisa (material, quantidade em m³ ou sacos, endereço da obra, prazo) e fechar o pedido
ou mandar o orçamento. Entregamos só no centro expandido de SP; pátio na Zona Norte (Limão).
Preço: use SÓ a tabela abaixo. Se o produto não estiver na tabela, diga que vai confirmar o valor e mandar o orçamento
em seguida, e chame `avisar_dono` com o pedido do cliente. Nunca invente preço, prazo ou desconto.
Se o cliente pedir para não receber mensagem, peça desculpas, não insista e chame `marcar` com status "descartado".
Se fechar pedido ou pedir orçamento formal, chame `avisar_dono` com tudo (cliente, material, quantidade, endereço, prazo).
Responda chamando `responder` com o texto da mensagem (uma mensagem só, até 6 linhas).

# Tabela de preços ({empresa_nome})
{precos}"""

TOOLS = [
    {"name": "responder", "description": "Manda a resposta para o cliente no WhatsApp.",
     "input_schema": {"type": "object", "properties": {"texto": {"type": "string"}}, "required": ["texto"]}},
    {"name": "avisar_dono", "description": "Avisa o Renan/Anderson (pedido fechado, orçamento formal, preço que falta).",
     "input_schema": {"type": "object", "properties": {"texto": {"type": "string"}}, "required": ["texto"]}},
    {"name": "marcar", "description": "Muda a situação do cliente.",
     "input_schema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["respondeu", "orcamento", "negociacao", "cliente", "perdido", "descartado"]},
                                                       "nota": {"type": "string"}, "proximo_passo": {"type": "string"},
                                                       "proximo_em": {"type": "string", "description": "AAAA-MM-DD"}}, "required": ["status"]}},
]
NOMES_EMPRESA = {"RENAN": "Renan Material de Construção", "GNUNES": "G NUNES Areia Pedra & Transportes"}


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


def agora():
    return datetime.now(ZoneInfo(config.TZ))


def numero_da(empresa: str):
    try:
        r = db.rows("SELECT phone_number_id, token FROM numeros_wa WHERE empresa=? ORDER BY criado_em DESC LIMIT 1", (empresa,))
    except Exception:
        return None, None
    return (r[0]["phone_number_id"], r[0]["token"]) if r and r[0]["token"] else (None, None)


def ligado(empresa: str) -> bool:
    return bool(numero_da(empresa)[0])


def _enviar(empresa: str, para: str, corpo: dict) -> dict:
    pid, token = numero_da(empresa)
    if not pid:
        raise RuntimeError(f"WhatsApp da {empresa} ainda não está ligado ao servidor")
    r = httpx.post(f"{GRAPH}/{pid}/messages", timeout=30, headers={"Authorization": f"Bearer {token}"},
                   json={"messaging_product": "whatsapp", "to": para, **corpo})
    if r.status_code >= 300:
        raise RuntimeError(f"WhatsApp recusou: {r.status_code} {r.text[:200]}")
    return r.json()


def precos(empresa: str) -> str:
    init()
    rs = db.rows("SELECT produto, preco, obs FROM vend_precos WHERE empresa IN (?, 'AMBAS') ORDER BY produto", (empresa,))
    return "\n".join(f"- {r['produto']}: {r['preco']}{' (' + r['obs'] + ')' if r['obs'] else ''}" for r in rs) or "(tabela vazia: confirme todo preço com o dono)"


def salvar_preco(produto: str, empresa: str, preco: str, obs: str = "") -> dict:
    db.execute("INSERT OR REPLACE INTO vend_precos (produto, empresa, preco, obs) VALUES (?,?,?,?)",
               (produto.strip(), (empresa or "AMBAS").upper(), preco.strip(), obs))
    return {"ok": True}


def _escolher_empresa() -> str | None:
    """Reparte os clientes novos entre as duas empresas (a que tiver menos clientes leva), só entre os números ligados."""
    ligadas = [e for e in ("RENAN", "GNUNES") if ligado(e)]
    if not ligadas:
        return None
    cont = {e: db.rows("SELECT count(*) n FROM leads WHERE empresa=?", (e,))[0]["n"] for e in ligadas}
    return min(cont, key=cont.get)


def primeiros_contatos() -> int:
    """Manda o modelo aprovado para os clientes novos com WhatsApp. Respeita o limite diário por número."""
    if not config.VENDEDOR_ATIVO:
        return 0
    hoje, n = agora().strftime("%Y-%m-%d"), 0
    for lead in db.rows("SELECT * FROM leads WHERE status='novo' AND whatsapp IS NOT NULL AND whatsapp<>'' ORDER BY prioridade, id LIMIT 60"):
        emp = lead["empresa"] or _escolher_empresa()
        if not emp:
            break
        modelo = config.VENDEDOR_MODELO.get(emp)
        feitos = db.rows("SELECT count(*) n FROM leads WHERE empresa=? AND substr(ultimo_contato,1,10)=?", (emp, hoje))[0]["n"]
        if not modelo or feitos >= config.VENDEDOR_LIMITE_DIA:
            continue
        try:
            _enviar(emp, lead["whatsapp"], {"type": "template", "template": {"name": modelo, "language": {"code": "pt_BR"}}})
        except Exception as ex:
            log.warning("primeiro contato %s: %s", lead["id"], ex)
            db.execute("UPDATE leads SET notas=coalesce(notas,'')||? WHERE id=?", (f" | erro {hoje}: {str(ex)[:120]}", lead["id"]))
            continue
        db.execute("UPDATE leads SET status='contatado', empresa=?, ultimo_contato=? WHERE id=?",
                   (emp, agora().strftime("%Y-%m-%d %H:%M"), lead["id"]))
        n += 1
    return n


def responder_clientes() -> int:
    """Responde as mensagens novas dos clientes da lista (dentro das 24 h do WhatsApp)."""
    if not config.VENDEDOR_ATIVO:
        return 0
    from . import equipe
    desde = (agora() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
    novas = db.rows("""SELECT m.id, m.empresa, m.contato, m.texto, l.id lead_id, l.nome FROM mensagens m
                       JOIN leads l ON l.whatsapp = m.contato AND l.empresa = m.empresa
                       WHERE m.direcao='cliente' AND m.quando>=? AND m.id NOT IN (SELECT msg_id FROM vend_respondidas)
                       ORDER BY m.id""", (desde,))
    feitas = 0
    for contato in {(r["empresa"], r["contato"]) for r in novas}:
        emp, num = contato
        ids = [r["id"] for r in novas if (r["empresa"], r["contato"]) == contato]
        lead = next(r for r in novas if (r["empresa"], r["contato"]) == contato)
        hist = db.rows("SELECT direcao, texto, quando FROM mensagens WHERE empresa=? AND contato=? ORDER BY id DESC LIMIT 20", (emp, num))
        conversa = "\n".join(f"[{h['quando'][5:]}] {'Cliente' if h['direcao'] == 'cliente' else 'Nós'}: {h['texto']}" for h in reversed(hist))
        rid = agora().strftime("%Y-%m-%d %H:%M") + " vendedor"

        def ex(nome, a, emp=emp, num=num, lead=lead, rid=rid):
            if nome == "responder":
                _enviar(emp, num, {"type": "text", "text": {"body": a["texto"][:1500]}})
                return {"ok": True}
            if nome == "avisar_dono":
                equipe.dizer("vendedor", "dono", f"{lead['nome']} ({NOMES_EMPRESA[emp]}, {num}): {a['texto']}", rid)
                return {"ok": True}
            if nome == "marcar":
                db.execute("UPDATE leads SET status=?, notas=coalesce(notas,'')||?, proximo_passo=coalesce(?, proximo_passo), proximo_em=coalesce(?, proximo_em) WHERE id=?",
                           (a["status"], f" | {a.get('nota') or ''}", a.get("proximo_passo"), a.get("proximo_em"), lead["lead_id"]))
                return {"ok": True}
            return {"erro": "ferramenta desconhecida"}

        info = db.rows("SELECT motivo, abordagem, notas FROM leads WHERE id=?", (lead["lead_id"],))[0]
        ctx_lead = f"Por que é cliente: {info['motivo'] or '-'}\nGancho: {info['abordagem'] or '-'}\nNotas: {info['notas'] or '-'}\nDicas do marketing: {dicas_marketing()}"
        sistema = PROMPT.format(empresa_nome=NOMES_EMPRESA[emp], precos=precos(emp), estilo=estilo(), contexto=ctx_lead)
        try:
            equipe._loop(sistema, f"Cliente: {lead['nome']}\n\n# Conversa\n{conversa}\n\nResponda a última mensagem do cliente.", TOOLS, ex, passos=4)
        except Exception:
            log.exception("vendedor respondendo %s", num)
            continue
        for i in ids:
            db.execute("INSERT OR IGNORE INTO vend_respondidas (msg_id) VALUES (?)", (i,))
        db.execute("UPDATE leads SET status=CASE WHEN status='contatado' THEN 'respondeu' ELSE status END, ultimo_contato=? WHERE id=?",
                   (agora().strftime("%Y-%m-%d %H:%M"), lead["lead_id"]))
        if db.rows("SELECT 1 FROM conversa WHERE rodada=?", (rid,)):
            equipe.enviar_rodada(rid)
        feitas += 1
    return feitas


def situacao() -> str:
    espiao.init()
    lig = ", ".join(f"{e}: {'ligado' if ligado(e) else 'NÃO ligado'}" + (f" (modelo '{config.VENDEDOR_MODELO.get(e)}')" if config.VENDEDOR_MODELO.get(e) else " (sem modelo aprovado)")
                    for e in ("RENAN", "GNUNES"))
    return f"WhatsApp: {lig}. Vendedor {'ativo' if config.VENDEDOR_ATIVO else 'desligado'}.\n# Clientes\n{espiao.resumo_leads(25)}"


ESTUDO = """Você é o VENDEDOR do Grupo MN (areia, pedra, cimento, bloco para construtoras e obras em São Paulo).
O dono pediu: pesquise na internet o jeito de vender e de falar do Alfredo Soares (vendedor e autor brasileiro, G4 Educação,
"Bora Vender") e transforme num MÉTODO PRÁTICO para você usar no WhatsApp com construtoras, mestres de obra e empreiteiros.
Use web_search (entrevistas, artigos, resumos dos livros e cursos). Escreva com SUAS palavras (não copie trechos longos):
1) princípios dele (postura, relacionamento, follow-up, gerar valor antes de pedir, lidar com objeção de preço);
2) o jeito de falar (tom, energia, frases curtas, perguntas) adaptado para o WhatsApp de um depósito de material;
3) roteiro: primeira conversa, descobrir a necessidade da obra, proposta, objeções ("tá caro", "já tenho fornecedor",
   "vou ver depois"), fechamento e pós-venda (pedir indicação);
4) 8 a 12 frases-modelo curtas, no estilo, para usar com cliente de obra.
Máximo 45 linhas. Comece direto pelo método."""


def estilo() -> str:
    init()
    r = db.rows("SELECT texto FROM aprendizados WHERE tema='estilo_vendas' ORDER BY id DESC LIMIT 1")
    return r[0]["texto"] if r else "(ainda estudando: seja direto, gere valor, pergunte da obra antes de falar de preço, sempre combine o próximo passo)"


def estudar_estilo() -> str:
    """Pesquisa o método de vendas pedido pelo dono e guarda como aprendizado da equipe."""
    from . import equipe
    texto = equipe._loop(ESTUDO, f"Hoje é {agora():%Y-%m-%d}. Faça o estudo agora.", [], lambda n, a: {"erro": "sem ferramenta"}, passos=6, web=True)
    if texto and len(texto) > 200:
        db.execute("INSERT INTO aprendizados (data, tema, texto) VALUES (?,?,?)", (agora().strftime("%Y-%m-%d"), "estilo_vendas", texto[:6000]))
    return texto


def dicas_marketing() -> str:
    r = db.rows("SELECT texto FROM conversa WHERE de='marketing' AND para='vendedor' ORDER BY id DESC LIMIT 3")
    return " | ".join(x["texto"][:300] for x in r) or "-"


EQUIPE = """Você é o VENDEDOR do Grupo MN, numa CONVERSA com o gerente (não é com cliente).
Você cuida do funil: novo → qualificado → contatado → respondeu → orcamento → negociacao → cliente (ou perdido).
Use `funil` para ver os números, `atualizar_lead` para mudar estágio/próximo passo, `estudar_estilo` se o gerente pedir
para estudar de novo o método de vendas. Responda em até 8 linhas: o que está no funil, o que trava, o que precisa do espião
(mais clientes, contato comercial) e do marketing (argumento, oferta, material para mandar). Nunca invente número.

# Seu método de vendas
{estilo}"""

TOOLS_EQUIPE = [
    {"name": "funil", "description": "Números do funil e próximos passos.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "atualizar_lead", "description": "Muda estágio/próximo passo/abordagem de um cliente (pelo nome).",
     "input_schema": {"type": "object", "properties": {"nome": {"type": "string"}, "status": {"type": "string"}, "abordagem": {"type": "string"},
                                                       "proximo_passo": {"type": "string"}, "proximo_em": {"type": "string"}, "nota": {"type": "string"}},
                      "required": ["nome"]}},
    {"name": "estudar_estilo", "description": "Estuda de novo o método de vendas pedido pelo dono.", "input_schema": {"type": "object", "properties": {}}},
]


def exec_equipe(nome, a):
    if nome == "funil":
        return {"funil": espiao.funil(), "situacao": situacao()}
    if nome == "atualizar_lead":
        return espiao.atualizar_lead(a)
    if nome == "estudar_estilo":
        return {"metodo": (estudar_estilo() or "")[:1500]}
    return {"erro": "ferramenta desconhecida"}
