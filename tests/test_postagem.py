"""Testes sem internet da publicação no Facebook e Instagram."""
import io, json, logging, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d = tempfile.mkdtemp()
os.environ.update(MK_AUTONOMO="nao", META_POSTAGEM="nao", DB_PATH=os.path.join(d, "t.db"), MK_PASTA=os.path.join(d, "mk"), URL_PUBLICA="https://x.test", META_TOKEN="SEGREDO")
import httpx
from PIL import Image
from fastapi.testclient import TestClient
from app import ads, config, db, email_envio, gerente, main, marketing, postagem

emails, ped, falha = [], [], {}
email_envio.enviar = lambda a, t, h=None: emails.append((a, h or t)) or True
postagem.ESPERA_S = 0
class R:
    def __init__(s, c, j): s.status_code, s._j = c, j
    def json(s): return s._j
def pedir(metodo, url, headers, timeout, params=None, data=None):
    assert "SEGREDO" not in url and "SEGREDO" not in json.dumps(params or data or {})
    cam = url.split("/v27.0/")[1]
    ped.append((metodo, cam, headers["Authorization"], params or data))
    if cam in falha:
        f = falha[cam]
        if isinstance(f, Exception): raise f
        return R(*f)
    return R(200, {"102733896078764": {"access_token": "PAG"}, "caixa": {"status_code": "FINISHED"}}.get(cam) or {"id": "caixa" if cam.endswith("/media") else "ID1"})
postagem.httpx.request = pedir
b = io.BytesIO(); Image.new("RGBA", (8, 10)).save(b, "PNG")
assert marketing._jpeg(b.getvalue())[:2] == b"\xff\xd8"

def nova(tok, tipo="imagem", quando="2020-01-01"):
    db.execute("INSERT INTO mk_ideias (token, data, dados, status, formato, publicar_em) VALUES (?,?,?,'pronta',?,?)",
               (tok, ads.hoje(), json.dumps({"titulo": tok, "por_que": "p", "fala": "f", "legenda": "LEG"}), tipo, quando))
    i = db.rows("SELECT id FROM mk_ideias WHERE token=?", (tok,))[0]["id"]
    marketing._guardar(i, "imagem", "jpg", b"i")
    if tipo == "video": marketing._guardar(i, "video", "mp4", b"v")
    return i
L = lambda t: db.rows("SELECT * FROM mk_ideias WHERE token=?", (t,))[0]
posts = lambda: [p for p in ped if p[0] == "POST"]
with TestClient(main.app) as c:
    a = nova("a"); ped.clear()
    assert not postagem.ligado()                                             # começa desligada, mesmo com chave
    c.post("/marketing/ideia/a/liberar"); marketing.publicar(a); assert not posts() and not L("a")["liberada_em"]
    assert postagem.testar() == {"Facebook": "OK", "Instagram": "OK"} and not posts()
    config.META_POSTAGEM = True
    marketing.post_do_dia(); assert not posts()                              # pronta, mas não liberada
    pag = c.get("/marketing/ideia/a").text; assert "Liberar para postar" in pag and "LEG" in pag and not L("a")["liberada_em"]
    c.post("/marketing/ideia/a/liberar"); assert not posts()
    c.post("/marketing/ideia/a/segurar"); marketing.post_do_dia(); assert not posts()
    c.post("/marketing/ideia/a/liberar"); marketing.post_do_dia()
    assert [p[1] for p in posts()] == ["102733896078764/photos", "17841474545043552/media", "17841474545043552/media_publish"]
    assert posts()[0][2] == "Bearer PAG" and L("a")["postada_em"] and emails[-1][0].startswith("Postado")
    n = nova("b", "video"); c.post("/marketing/ideia/b/liberar"); k = len(posts()); marketing.post_do_dia(); assert len(posts()) == k  # um por dia
    db.execute("UPDATE mk_ideias SET postada_em='2020-01-02' WHERE token='a'")
    falha["17841474545043552/media_publish"] = httpx.ReadTimeout("SEGREDO")
    marketing.post_do_dia(); r = L("b")
    assert r["fb_id"] and not r["ig_id"] and r["post_status"] == "erro" and "olhe antes" in r["post_erro"] and "SEGREDO" not in r["post_erro"]
    k = len(posts()); marketing.post_do_dia(); assert len(posts()) == k     # não repete sozinho
    falha.clear(); c.post("/marketing/ideia/b/liberar")
    novos = [p[1] for p in posts()[k:]]; assert novos == ["17841474545043552/media", "17841474545043552/media_publish"] and L("b")["postada_em"]
    nova("f", quando="2099-01-01"); c.post("/marketing/ideia/f/liberar"); db.execute("UPDATE mk_ideias SET postada_em='2020-01-02' WHERE token='b'")
    k = len(posts()); marketing.post_do_dia(); assert len(posts()) == k     # ainda não chegou a data
    nova("g"); c.post("/marketing/ideia/g/recusar"); assert L("g")["status"] == "recusada"
    falha["102733896078764"] = (400, {"error": {"code": 190, "message": "expirou"}})
    ads.disponivel = lambda: False; gerente._financeiro_no_ar = lambda: True
    assert any(p[0] == "meta" and "190" in p[1] for p in gerente.conferir()["problemas"])
    assert c.get("/privacidade").status_code == 200
print("OK postagem")
