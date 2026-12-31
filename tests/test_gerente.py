"""Testes sem internet do gerente."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"))
from datetime import datetime
from zoneinfo import ZoneInfo
from app import ads, db, email_envio, gerente, main, marketing

emails, refeitos = [], []
email_envio.enviar = lambda a, t, h=None, cabecalhos=None: emails.append((a, t)) or True
ads.disponivel, ads.testar_acesso = (lambda: True), (lambda: {"RENAN": "OK (7)", "GNUNES": "OK (4)"})
no_ar = {"v": True}
gerente._financeiro_no_ar = lambda: no_ar["v"]
db.init(); marketing.init(); gerente.init()
T = lambda h, m=5, d=31: datetime(2026, 12, d, h, m, tzinfo=ZoneInfo("America/Sao_Paulo"))
db.execute("INSERT INTO mk_ideias (token, data, dados) VALUES ('tok','2026-12-30',?)", (json.dumps({"titulo": "Saco ou granel"}),))

gerente.ronda(lambda: refeitos.append(1), T(7, 35)); assert not refeitos and not emails          # ainda no prazo
def refaz(): refeitos.append(1); db.execute("INSERT INTO relatorios (data, texto, enviado) VALUES ('2026-12-31','x',1)")
gerente.ronda(refaz, T(8)); assert refeitos == [1] and not emails                                # atrasou: refez e resolveu
no_ar["v"] = False
gerente.ronda(refaz, T(23)); assert not emails                                                   # de noite não incomoda
gerente.ronda(refaz, T(9)); gerente.ronda(refaz, T(10)); assert not emails   # avisos agora vão pela conversa do gerente
gerente.cobranca(T(17, 45)); a, t = emails[-1]
assert "Saco ou granel" in t and "/marketing/ideia/tok" in t and "Pagar o Google AI" in t and "fora do ar" in t and "Railway: o" not in t
db.execute("UPDATE relatorios SET enviado=0")
gerente.ronda(refaz, T(11)); assert refeitos == [1]                                              # só refaz uma vez por dia
import types
from app import agent
class B:
    def __init__(s, **k): s.__dict__.update(k)
    def model_dump(s): return dict(s.__dict__)
passo = []
def create(**k):
    passo.append({t["name"] for t in k["tools"]})
    if len(passo) == 1:
        return types.SimpleNamespace(stop_reason="tool_use", content=[B(type="tool_use", id=str(n), name="salvar_aprendizado", input={"tema": "criacao", "texto": f"dica {n}"}) for n in range(6)])
    return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="Estudei fotos de obra.")])
agent._cli, agent._modelo = types.SimpleNamespace(messages=types.SimpleNamespace(create=create)), "fake"
gerente.estudar()
assert passo[0] == {"salvar_aprendizado", "web_search"} and len(db.rows("SELECT * FROM aprendizados")) == 4
gerente.cobranca(); assert "Estudei fotos de obra." in emails[-1][1]
print("OK gerente")
