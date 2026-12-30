"""Facebook/Instagram Ads (Marketing API): leitura de resultados. Só funciona depois de criar a conta de anúncios."""
import httpx

from . import config

GRAPH = "https://graph.facebook.com/v21.0"


def disponivel() -> bool:
    return bool(config.META_ADS_TOKEN and config.CONTAS_META)


def desempenho(empresa: str, periodo: str = "last_7d") -> dict:
    conta = config.CONTAS_META.get((empresa or "").upper())
    if not conta:
        return {"erro": f"conta de anúncios do Facebook da {empresa} não configurada"}
    r = httpx.get(f"{GRAPH}/{conta}/insights", timeout=60, params={
        "access_token": config.META_ADS_TOKEN, "level": "campaign", "date_preset": periodo,
        "fields": "campaign_id,campaign_name,spend,impressions,clicks,cpc,actions,cost_per_action_type"})
    if r.status_code >= 400:
        return {"erro": r.text[:500]}
    linhas = []
    for d in r.json().get("data", []):
        acoes = {a["action_type"]: a["value"] for a in d.get("actions", [])}
        linhas.append({"campanha": d.get("campaign_name"), "gasto": float(d.get("spend", 0)), "cliques": int(d.get("clicks", 0)),
                       "impressoes": int(d.get("impressions", 0)),
                       "conversas_whatsapp": acoes.get("onsite_conversion.messaging_conversation_started_7d"),
                       "leads": acoes.get("lead")})
    return {"empresa": empresa, "periodo": periodo, "campanhas": linhas}
