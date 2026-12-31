"""Ligação dos WhatsApps da Renan e da G NUNES em coexistência (o número continua no app do celular).

Fluxo: o dono abre /conectar?senha=...&empresa=RENAN no computador, clica no botão, entra no Facebook,
escolhe "conectar o WhatsApp Business que já uso" e lê o QR code com o celular da empresa.
O servidor troca o código por uma chave da empresa, liga o webhook da conta e pede o histórico.
O agente continua só LENDO: nada aqui envia mensagem para cliente."""
import json
import logging

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import config, db

log = logging.getLogger("conexao_wa")
rota = APIRouter()
GRAPH = "https://graph.facebook.com/v23.0"

SCHEMA = """
CREATE TABLE IF NOT EXISTS numeros_wa (
    phone_number_id TEXT PRIMARY KEY,
    empresa TEXT, waba_id TEXT, numero TEXT, nome TEXT, token TEXT,
    criado_em TEXT DEFAULT (datetime('now','localtime'))
);
"""


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)
    carregar()


def carregar():
    """Junta os números ligados pelo botão aos que vierem na variável WA_NUMEROS."""
    for r in db.rows("SELECT phone_number_id, empresa FROM numeros_wa"):
        config.NUMEROS.setdefault(r["phone_number_id"], r["empresa"])


def _senha_ok(senha: str | None) -> bool:
    return bool(config.WA_VERIFY_TOKEN) and senha == config.WA_VERIFY_TOKEN


PAGINA = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ligar WhatsApp – Agente de Tráfego</title>
<style>body{font-family:Arial;max-width:640px;margin:40px auto;line-height:1.5;padding:0 16px}
button{font-size:18px;padding:14px 22px;border:0;border-radius:8px;background:#1877f2;color:#fff;cursor:pointer}
#st{margin-top:20px;padding:12px;border-radius:8px;background:#f3f3f3;white-space:pre-wrap}</style></head><body>
<h1>Ligar o WhatsApp da __EMPRESA__</h1>
<p>1. Clique no botão e entre com o Facebook do Grupo MN.<br>
2. Quando perguntar, escolha <b>conectar o app WhatsApp Business que já uso</b> e o número da __EMPRESA__.<br>
3. Leia o QR code com o celular desse número (WhatsApp Business &gt; Dispositivos conectados).<br>
O número continua funcionando normal no celular. O agente só lê as conversas.</p>
<button id="b" onclick="ligar()">Ligar WhatsApp da __EMPRESA__</button>
<div id="st">Aguardando…</div>
<script>
var dados = {empresa: "__EMPRESA__", senha: "__SENHA__"};
function st(t){document.getElementById('st').textContent = t;}
window.fbAsyncInit = function(){ FB.init({appId: "__APP_ID__", autoLogAppEvents: true, xfbml: true, version: "v23.0"}); };
window.addEventListener('message', function(ev){
  if (!/facebook\\.com$/.test(new URL(ev.origin).hostname)) return;
  try { var d = JSON.parse(ev.data); } catch(e){ return; }
  if (d.type !== 'WA_EMBEDDED_SIGNUP') return;
  if (d.data) { dados.waba_id = d.data.waba_id || dados.waba_id; dados.phone_number_id = d.data.phone_number_id || dados.phone_number_id; }
  dados.evento = d.event;
  if (d.event === 'CANCEL') st('Cancelado na etapa: ' + JSON.stringify(d.data));
  enviar();
});
function ligar(){
  st('Abrindo o Facebook…');
  FB.login(function(r){
    if (r.authResponse && r.authResponse.code){ dados.code = r.authResponse.code; enviar(); }
    else st('Não terminou o login no Facebook.');
  }, {config_id: "__CONFIG_ID__", response_type: "code", override_default_response_type: true,
      extras: {setup: {}, featureType: "whatsapp_business_app_onboarding", sessionInfoVersion: "3"}});
}
var enviado = false;
function enviar(){
  if (enviado || !dados.code || !dados.waba_id) return;
  enviado = true; st('Ligando no servidor…');
  fetch('/conectar/salvar', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(dados)})
    .then(function(r){ return r.json(); }).then(function(j){ st(j.mensagem || JSON.stringify(j)); })
    .catch(function(e){ enviado = false; st('Erro: ' + e); });
}
</script>
<script async defer crossorigin="anonymous" src="https://connect.facebook.net/pt_BR/sdk.js"></script>
</body></html>"""


@rota.get("/conectar", response_class=HTMLResponse)
async def conectar(senha: str = "", empresa: str = "RENAN"):
    if not _senha_ok(senha):
        raise HTTPException(403, "senha inválida")
    if not (config.META_APP_ID and config.WA_CONFIG_ID):
        return HTMLResponse("<p>Falta configurar META_APP_ID e WA_CONFIG_ID no Railway.</p>")
    empresa = "GNUNES" if "NUNES" in empresa.upper() else "RENAN"
    return (PAGINA.replace("__EMPRESA__", empresa).replace("__SENHA__", senha)
            .replace("__APP_ID__", config.META_APP_ID).replace("__CONFIG_ID__", config.WA_CONFIG_ID))


async def _graph(c: httpx.AsyncClient, metodo: str, caminho: str, token: str, **kw):
    r = await c.request(metodo, f"{GRAPH}/{caminho}", headers={"Authorization": f"Bearer {token}"}, **kw)
    try:
        j = r.json()
    except Exception:
        j = {"texto": r.text}
    if r.status_code >= 400:
        log.warning("Graph %s %s → %s %s", metodo, caminho, r.status_code, j)
    return r.status_code, j


@rota.post("/conectar/salvar")
async def salvar(request: Request):
    d = await request.json()
    if not _senha_ok(d.get("senha")):
        raise HTTPException(403, "senha inválida")
    empresa = "GNUNES" if "NUNES" in str(d.get("empresa", "")).upper() else "RENAN"
    waba, code = str(d.get("waba_id") or ""), d.get("code")
    if not (waba and code):
        raise HTTPException(400, "faltou o código ou a conta do WhatsApp")
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.get(f"{GRAPH}/oauth/access_token", params={
            "client_id": config.META_APP_ID, "client_secret": config.WA_APP_SECRET, "code": code})
        tok = r.json().get("access_token")
        if not tok:
            log.warning("troca do código falhou: %s", r.text)
            return {"ok": False, "mensagem": "A Meta não aceitou o código. Clique no botão de novo."}
        _, sub = await _graph(c, "POST", f"{waba}/subscribed_apps", tok)
        _, nums = await _graph(c, "GET", f"{waba}/phone_numbers", tok,
                               params={"fields": "id,display_phone_number,verified_name"})
        lista = nums.get("data", [])
        pid = str(d.get("phone_number_id") or (lista[0]["id"] if lista else ""))
        info = next((n for n in lista if n.get("id") == pid), {})
        if not pid:
            return {"ok": False, "mensagem": "Ligou a conta, mas não achei o número. Me avise."}
        db.execute("""INSERT OR REPLACE INTO numeros_wa (phone_number_id, empresa, waba_id, numero, nome, token)
                      VALUES (?,?,?,?,?,?)""", (pid, empresa, waba, info.get("display_phone_number"),
                                                info.get("verified_name"), tok))
        config.NUMEROS[pid] = empresa
        # pede contatos e o histórico de até 6 meses (só vale nas primeiras 24 h depois de ligar)
        sync = {}
        for tipo in ("smb_app_state_sync", "history"):
            _, sync[tipo] = await _graph(c, "POST", f"{pid}/smb_app_data", tok,
                                         json={"messaging_product": "whatsapp", "sync_type": tipo})
    log.info("WhatsApp %s ligado: pid=%s waba=%s sub=%s sync=%s", empresa, pid, waba, sub, json.dumps(sync)[:300])
    return {"ok": True, "phone_number_id": pid, "mensagem":
            f"Pronto! WhatsApp da {empresa} ({info.get('display_phone_number') or pid}) ligado. "
            "O histórico das conversas vai chegando nos próximos minutos."}


@rota.get("/conectar/status")
async def status(senha: str = ""):
    if not _senha_ok(senha):
        raise HTTPException(403, "senha inválida")
    nums = db.rows("SELECT phone_number_id, empresa, waba_id, numero, nome, criado_em FROM numeros_wa")
    por = db.rows("SELECT empresa, direcao, count(*) n FROM mensagens GROUP BY empresa, direcao")
    return {"numeros": nums, "mensagens": por, "numeros_ativos": config.NUMEROS}
