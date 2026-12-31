"""Teste sem internet: gerente conversa com o tráfego, pede ao dono e a conversa sai em um e-mail."""
import os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"))
from app import ads, agent, db, email_envio, equipe, gerente, marketing

emails = []
email_envio.enviar = lambda a, t, h=None, cabecalhos=None: emails.append((a, t, h, cabecalhos)) or True
ads.disponivel, ads.testar_acesso = (lambda: True), (lambda: {"RENAN": "OK", "GNUNES": "OK"})
ads.desempenho = lambda e, p="LAST_7_DAYS": {"campanhas": [{"nome": "Areia", "custo": 120, "conversoes": 3}]}
gerente._financeiro_no_ar = lambda: True
db.init(); marketing.init(); gerente.init(); equipe.init()

class B:
    def __init__(s, **k): s.__dict__.update(k)
    def model_dump(s): return dict(s.__dict__)
roteiro = {}
def create(**k):
    quem = "gerente" if "GERENTE dos agentes" in k["system"] else "trafego" if "CONVERSA com o gerente" in k["system"] else "outro"
    n = roteiro.get(quem, 0); roteiro[quem] = n + 1
    if quem == "gerente":
        if n == 0:
            return types.SimpleNamespace(stop_reason="tool_use", content=[
                B(type="tool_use", id="a", name="ads_desempenho", input={"empresa": "RENAN"}),
                B(type="tool_use", id="b", name="falar_com", input={"agente": "trafego", "mensagem": "A campanha Areia está com 3 clientes por R$ 120. Dá para baixar o custo?"})])
        if n == 1:
            return types.SimpleNamespace(stop_reason="tool_use", content=[B(type="tool_use", id="c", name="pedir_ao_dono", input={"texto": "Renan, ligue o WhatsApp da G NUNES (QR code)."})])
        return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="Combinado: tráfego negativa 'emprego' e me mostra o custo amanhã.")])
    if quem == "trafego":
        return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="Negativei 'vaga emprego' (R$ 18 sem cliente).\nCusto deve cair.")])
    return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="ok")])
agent._cli, agent._modelo = types.SimpleNamespace(messages=types.SimpleNamespace(create=create)), "fake"

equipe.rodada()
conv = db.rows("SELECT de, para, texto, enviado FROM conversa ORDER BY id")
assert [(c["de"], c["para"]) for c in conv] == [("gerente", "trafego"), ("trafego", "gerente"), ("gerente", "dono"), ("gerente", "todos")], conv
assert all(c["enviado"] == 1 for c in conv)
assert len(emails) == 1 and emails[0][0] == equipe.ASSUNTO and emails[0][3]["References"] == equipe.RAIZ
h = emails[0][2]
assert "Precisa de você (1)" in h and "Gestor de Tráfego" in h and "Negativei" in h and "<br>" in h

# rodada sem novidade: não manda e-mail
roteiro.clear()
def calado(**k): return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="sem novidade")])
agent._cli = types.SimpleNamespace(messages=types.SimpleNamespace(create=calado))
equipe.rodada(); assert len(emails) == 1

# limite de 3 pedidos ao dono por dia
ex = equipe._exec_gerente("r")
for i in range(3): ex("pedir_ao_dono", {"texto": f"p{i}"})
assert "recusado" in ex("pedir_ao_dono", {"texto": "p4"})

# relatório da manhã entra na conversa
assert equipe.relatorio_na_conversa("Gestor de tráfego – 01/01\nRENAN: R$ 50") and len(emails) == 2
print("OK equipe")

# dono manda mensagem: gerente pausa campanha e responde na hora (não conta como pedido ao dono)
pausadas = []
ads.mudar_status_campanha = lambda e, cid, ativar, motivo="": pausadas.append((e, cid, ativar)) or {"ok": True}
passo = {"n": 0}
def dono(**k):
    passo["n"] += 1
    if passo["n"] == 1:
        assert "MENSAGEM DO DONO AGORA" in k["messages"][0]["content"]
        return types.SimpleNamespace(stop_reason="tool_use", content=[B(type="tool_use", id="p", name="pausar_campanha",
                                     input={"empresa": "GNUNES", "campanha_id": 123, "motivo": "feriado"})])
    return types.SimpleNamespace(stop_reason="end_turn", content=[B(type="text", text="Pausei a campanha 123 da G NUNES. Volto dia 04/01.")])
agent._cli = types.SimpleNamespace(messages=types.SimpleNamespace(create=dono))
antes = equipe._pedidos_hoje()
equipe.responder_dono("pausa tudo até dia 04/01", "e-mail")
assert pausadas == [("GNUNES", 123, False)], pausadas
assert equipe._pedidos_hoje() == antes
assert "Pausei a campanha 123" in emails[-1][2] and "/falar?senha=" in emails[-1][2]

from app import caixa_email
r = caixa_email.limpar_resposta("Pode pausar sim até dia 4.\r\n\r\nEm qua., 31 de dez. de 2026 08:55, Gestor escreveu:\r\n> Renan, pauso?")
assert r == "Pode pausar sim até dia 4.", r
r = caixa_email.limpar_resposta("Sim, pausa.\n________________________________\nDe: Gestor de Tráfego\nEnviado: ...")
assert r == "Sim, pausa.", r
print("OK dono")
