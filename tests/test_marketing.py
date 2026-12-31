"""Testes sem internet dos agentes de marketing."""
import base64, os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d = tempfile.mkdtemp()
os.environ.update(MK_AUTONOMO="nao", META_POSTAGEM="nao", DB_PATH=os.path.join(d, "t.db"), MK_PASTA=os.path.join(d, "mk"), URL_PUBLICA="https://x.test")
from fastapi.testclient import TestClient
from app import agent, config, db, email_envio, gemini, main, marketing

emails, pedidos = [], []
marketing._jpeg = lambda b: b
email_envio.enviar = lambda a, t, h=None: emails.append((a, h or t)) or True
ideia = {"formato": "video"} | {k: f"{k} <b>x</b>" for k in ("titulo", "por_que", "fala", "legenda", "prompt_imagem", "prompt_video")}


class B:
    def __init__(s, **k): s.__dict__.update(k)
    def model_dump(s): return dict(s.__dict__)


usadas = []
def create(**k):
    usadas.append({t["name"] for t in k["tools"]})
    return types.SimpleNamespace(stop_reason="tool_use", content=[B(type="tool_use", id="1", name="entregar_ideias", input={"ideias": [ideia] * 7})])
agent._cli, agent._modelo = types.SimpleNamespace(messages=types.SimpleNamespace(create=create)), "fake"


class Resp:
    status_code, text = 200, ""
    def __init__(s, tipo): s.tipo = tipo
    def json(s): return {"steps": [{"type": "user_input", "content": [{"type": "image", "data": "ZXJyYWRv"}]},
                                   {"type": "model_output", "content": [{"type": s.tipo, "data": base64.b64encode(s.tipo.encode()).decode()}]}]}
def post(url, headers, json, timeout):
    pedidos.append(json); return Resp(json["response_format"]["type"])
gemini.httpx = types.SimpleNamespace(post=post)

with TestClient(main.app) as c:
    assert marketing.buscar_ideias() == 7
    assert not any(n.startswith(("ads_alterar", "ads_negativar", "ads_pausar", "ads_adicionar")) for n in usadas[0])
    assert "<b>x</b>" not in emails[0][1]                       # texto do modelo é escapado
    t = db.rows("SELECT token FROM mk_ideias ORDER BY id")
    t1, t2, t3 = [r["token"] for r in t][:3]
    assert [r["formato"] for r in db.rows("SELECT formato FROM mk_ideias ORDER BY id")] == ["video"] * 2 + ["imagem"] * 5
    assert c.get(f"/marketing/ideia/{t1}").status_code == 200
    assert db.rows("SELECT status FROM mk_ideias WHERE token=?", (t1,))[0]["status"] == "pendente"   # abrir o link não aprova
    c.post(f"/marketing/ideia/{t1}/aprovar")
    assert db.rows("SELECT status FROM mk_ideias WHERE token=?", (t1,))[0]["status"] == "aprovada" and not pedidos  # sem chave: fila
    config.GEMINI_API_KEY = "k"
    marketing.produzir_pendentes()
    assert len(pedidos) == 3 and emails[-1][0].startswith("Escolha")
    marketing.produzir_pendentes(); assert len(pedidos) == 3    # não recria o personagem
    p = db.rows("SELECT token FROM mk_arquivos LIMIT 1")[0]["token"]
    c.post(f"/marketing/personagem/{p}")                        # escolher já produz a ideia da fila
    assert db.rows("SELECT status FROM mk_ideias WHERE token=?", (t1,))[0]["status"] == "pronta" and len(pedidos) == 5
    v = db.rows("SELECT token FROM mk_arquivos WHERE tipo='video'")[0]["token"]
    assert c.get(f"/marketing/arquivo/{v}").content == b"video"
    assert c.get("/marketing/arquivo/inventado").status_code == 404
    db.execute("UPDATE mk_ideias SET publicar_em='2020-01-01' WHERE token=?", (t1,))
    n = len(emails); marketing.post_do_dia(); marketing.post_do_dia()
    assert len(emails) == n + 1 and emails[-1][0].startswith("Post de hoje")                          # um por dia
    c.post(f"/marketing/ideia/{t1}/postada"); assert "postada em" in marketing.resumo()
    c.post(f"/marketing/ideia/{t3}/aprovar"); assert len(pedidos) == 6                                # imagem não gera vídeo
    lote = db.rows("SELECT lote FROM mk_ideias LIMIT 1")[0]["lote"]
    assert c.get(f"/marketing/semana/{lote}").status_code == 200
    config.MK_TETO_USD_MES = gemini.gasto_mes() + 0.05          # teto do mês trava
    c.post(f"/marketing/ideia/{t2}/aprovar")
    r = db.rows("SELECT status, erro FROM mk_ideias WHERE token=?", (t2,))[0]
    assert r["status"] == "erro" and "teto" in r["erro"] and len(pedidos) == 6
print("OK marketing")
