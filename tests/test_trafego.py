"""Testes sem internet do Agente de Tráfego."""
import os, sys, tempfile, time, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["WA_NUMEROS"] = "111:RENAN,222:GNUNES"
os.environ["WA_VERIFY_TOKEN"] = "senha"
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi.testclient import TestClient
from app import main, db, agent, ads, config

ontem = datetime.now(ZoneInfo("America/Sao_Paulo")) - timedelta(days=1)
ts = str(int(ontem.replace(hour=10).timestamp()))
payload = {"entry": [{"changes": [
    {"field": "messages", "value": {"metadata": {"phone_number_id": "111"},
        "contacts": [{"wa_id": "5511988887777", "profile": {"name": "Carlos Obra"}}],
        "messages": [{"id": "w1", "from": "5511988887777", "timestamp": ts, "type": "text", "text": {"body": "Quanto 5 metros de areia média em Pinheiros?"},
                      "referral": {"source_type": "ad", "headline": "Areia com entrega"}}]}},
    {"field": "smb_message_echoes", "value": {"metadata": {"phone_number_id": "111"},
        "message_echoes": [{"id": "w2", "from": "5511913615663", "to": "5511988887777", "timestamp": ts, "type": "text", "text": {"body": "R$ 175 o metro, entrega amanhã"}}]}},
    {"field": "history", "value": {"metadata": {"phone_number_id": "222"}, "history": [{"threads": [{"id": "5511977776666",
        "messages": [{"id": "h1", "from": "5511977776666", "timestamp": ts, "type": "text", "text": {"body": "preciso de pedra 1, 10 metros"}}]}]}]}}]}]}

with TestClient(main.app) as cli:
    assert cli.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "senha", "hub.challenge": "42"}).text == "42"
    assert cli.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"}).status_code == 403
    assert cli.post("/webhook", json=payload).status_code == 200
    cli.post("/webhook", json=payload)  # duplicado não grava de novo
    assert cli.get("/").json()["mensagens_lidas"] == 3
    assert "Privacidade" in cli.get("/privacidade").text

res = agent.resumo_whatsapp(ontem.strftime("%Y-%m-%d"))
assert "CLIENTE NOVO" in res and "VEIO DE ANÚNCIO" in res and "GNUNES: 1 conversas" in res, res
print(res[:500])

# trava de verba (Google Ads falso)
camps = [{"campanha_id": 1, "nome": "Areia", "status": "ENABLED", "verba_diaria": 100.0, "verba_compartilhada": False},
         {"campanha_id": 2, "nome": "Pedra", "status": "ENABLED", "verba_diaria": 50.0, "verba_compartilhada": False}]
ads.desempenho = lambda e, p="LAST_7_DAYS": {"campanhas": [dict(c) for c in camps]}
ads._query = lambda e, q: [types.SimpleNamespace(campaign_budget=types.SimpleNamespace(resource_name="customers/1/campaignBudgets/9"))]
class FakeSvc:
    def mutate_campaign_budgets(self, **k):
        camps[0]["verba_diaria"] = k["operations"][0].update.amount_micros / 1e6
class FakeOp:
    def __init__(self): self.update = types.SimpleNamespace(resource_name="", amount_micros=0); self.update_mask = types.SimpleNamespace(paths=[])
ads._cliente = types.SimpleNamespace(get_type=lambda n: FakeOp(), get_service=lambda n: FakeSvc())
config.CONTAS_ADS["RENAN"] = "123"
config.GADS_DEVELOPER_TOKEN = config.GADS_REFRESH_TOKEN = "x"
# modo só leitura (padrão) recusa toda alteração
assert config.GADS_SOMENTE_LEITURA is True
for nome, extra in [("ads_alterar_verba", {"nova_verba": 90}), ("ads_negativar_termo", {"termo": "x"}),
                    ("ads_adicionar_palavra", {"grupo_id": 1, "palavra": "x"}), ("ads_pausar_palavra", {"grupo_id": 1, "criterio_id": 1})]:
    r = agent.executar(nome, {"empresa": "RENAN", "campanha_id": 1, "motivo": "t", **extra})
    assert "só leitura" in r.get("recusado_pela_trava", ""), (nome, r)
config.GADS_SOMENTE_LEITURA = False
r = agent.executar("ads_alterar_verba", {"empresa": "RENAN", "campanha_id": 1, "nova_verba": 150, "motivo": "t"})
assert "recusado_pela_trava" in r, r   # +50% não pode
r = agent.executar("ads_alterar_verba", {"empresa": "RENAN", "campanha_id": 1, "nova_verba": 115, "motivo": "t"})
assert "recusado_pela_trava" in r and "teto" in r["recusado_pela_trava"], r   # passaria do total inicial (150)
r = agent.executar("ads_alterar_verba", {"empresa": "RENAN", "campanha_id": 1, "nova_verba": 80, "motivo": "t"})
assert r.get("ok"), r
camps[0]["verba_diaria"] = 80.0
r = agent.executar("ads_alterar_verba", {"empresa": "RENAN", "campanha_id": 2, "nova_verba": 60, "motivo": "t"})
assert r.get("ok"), r   # tirou 20 de uma, pôs 10 em outra: dentro do teto
print("travas ok:", r)

# ciclo do Claude falso
class B:
    def __init__(s, **k): s.__dict__.update(k)
    def model_dump(s): return {k: v for k, v in s.__dict__.items()}
class R:
    def __init__(s, content, stop): s.content, s.stop_reason = content, stop
passo = {"n": 0}
def create(**k):
    passo["n"] += 1
    if passo["n"] == 1:
        return R([B(type="tool_use", id="t1", name="salvar_aprendizado", input={"tema": "negativas", "texto": "negativar 'emprego'"})], "tool_use")
    return R([B(type="text", text="Gestor de tráfego – hoje\nTudo certo.")], "end_turn")
agent._cli = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
agent._modelo = "fake"
txt = agent.rodar_dia()
assert txt.startswith("Gestor de tráfego") and db.rows("SELECT * FROM aprendizados")
agent._cli = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: R([], "max_tokens")))
try:
    agent.rodar_dia(); raise SystemExit("deveria falhar com relatório vazio")
except RuntimeError as ex:
    assert "vazio" in str(ex)
print("OK trafego")
