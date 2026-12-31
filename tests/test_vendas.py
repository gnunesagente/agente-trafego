"""Espião guarda clientes sem repetir; vendedor reparte entre as empresas, manda modelo e responde quem respondeu."""
import os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d = tempfile.mkdtemp()
os.environ.update(DB_PATH=os.path.join(d, "t.db"), MK_PASTA=os.path.join(d, "mk"), VENDEDOR_MODELO="RENAN:oi_renan,GNUNES:oi_gnunes")
from app import agent, conexao_wa, config, db, email_envio, equipe, espiao, marketing, vendedor
db.init(); conexao_wa.init(); marketing.init(); equipe.init(); espiao.init(); vendedor.init()
email_envio.enviar = lambda *a, **k: True
assert espiao.salvar_lead({"nome": "Construtora X", "whatsapp": "(11) 98888-7777", "fonte": "s", "motivo": "m", "prioridade": 1})["ok"]
assert espiao.salvar_lead({"nome": "Outra", "whatsapp": "11988887777", "fonte": "s", "motivo": "m", "prioridade": 1}).get("ja_existe")
espiao.salvar_lead({"nome": "Obra Y", "whatsapp": "11977776666", "fonte": "s", "motivo": "m", "prioridade": 2})
db.execute("INSERT INTO numeros_wa (phone_number_id, empresa, token) VALUES ('p1','RENAN','t1'),('p2','GNUNES','t2')")
env = []
vendedor._enviar = lambda e, para, corpo: env.append((e, para, corpo.get("type"))) or {}
assert vendedor.primeiros_contatos() == 2
assert sorted(e for e, _, _ in env) == ["GNUNES", "RENAN"]             # um cliente para cada empresa
assert vendedor.primeiros_contatos() == 0                               # não manda de novo
lead = db.rows("SELECT * FROM leads WHERE nome='Construtora X'")[0]
db.salvar_mensagem({"wa_id": "w1", "empresa": lead["empresa"], "contato": lead["whatsapp"], "nome": None, "direcao": "cliente",
                    "tipo": "text", "texto": "Quanto o m³ de areia?", "quando": vendedor.agora().strftime("%Y-%m-%d %H:%M")})
class B:
    def __init__(s, **k): s.__dict__.update(k)
    def model_dump(s): return dict(s.__dict__)
n = {"i": 0}
def create(**k):
    n["i"] += 1
    if n["i"] == 1:
        assert "Tabela de preços" in k["system"]
        return types.SimpleNamespace(stop_reason="tool_use", content=[B(type="tool_use", id="r", name="responder", input={"texto": "Vou confirmar e já mando."}),
                                                                       B(type="tool_use", id="d", name="avisar_dono", input={"texto": "Pediu areia"})])
    return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="ok")])
agent._cli, agent._modelo = types.SimpleNamespace(messages=types.SimpleNamespace(create=create)), "fake"
env.clear()
assert vendedor.responder_clientes() == 1 and env == [(lead["empresa"], lead["whatsapp"], "text")]
assert vendedor.responder_clientes() == 0                               # não responde duas vezes
assert db.rows("SELECT status FROM leads WHERE id=?", (lead["id"],))[0]["status"] == "respondeu"
assert db.rows("SELECT count(*) n FROM conversa WHERE de='vendedor' AND para='dono'")[0]["n"] == 1
print("OK vendas")
