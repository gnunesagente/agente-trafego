"""Modo sozinho: ideia nasce aprovada, pendentes são aprovadas, pronta é liberada e busca ideias quando acabam."""
import os, sys, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
d = tempfile.mkdtemp()
os.environ.update(MK_AUTONOMO="sim", DB_PATH=os.path.join(d, "t.db"), MK_PASTA=os.path.join(d, "mk"), URL_PUBLICA="https://x.test")
from app import ads, config, db, marketing
db.init(); marketing.init()
assert config.MK_AUTONOMO and config.META_POSTAGEM
buscou = []
marketing.buscar_ideias = lambda: buscou.append(1) or 0
db.execute("INSERT INTO mk_ideias (token, data, dados, formato, status) VALUES ('a','2026-12-31',?, 'imagem','pendente')", (json.dumps({"titulo": "x"}),))
db.execute("INSERT INTO mk_ideias (token, data, dados, formato, status) VALUES ('b','2026-12-31',?, 'imagem','pronta')", (json.dumps({"titulo": "y"}),))
marketing.autonomo()
r = {x["token"]: x for x in db.rows("SELECT * FROM mk_ideias")}
assert r["a"]["status"] == "aprovada" and r["b"]["liberada_em"] == ads.hoje()
assert buscou == []          # tem 2 na fila: não busca
db.execute("UPDATE mk_ideias SET postada_em='2026-12-31'")
marketing.autonomo(); marketing.autonomo()
assert buscou == [1]         # acabou a fila: busca uma vez por dia
print("OK autonomo")
