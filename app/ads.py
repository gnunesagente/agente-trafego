"""Google Ads: leitura de resultados e ações (com travas de segurança)."""
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config, db

log = logging.getLogger("ads")
_cliente = None


def hoje() -> str:
    return datetime.now(ZoneInfo(config.TZ)).strftime("%Y-%m-%d")


def disponivel() -> bool:
    tem_acesso = config.GADS_SERVICE_ACCOUNT_JSON or (config.GADS_DEVELOPER_TOKEN and config.GADS_REFRESH_TOKEN)
    return bool(tem_acesso and config.CONTAS_ADS)


def _credencial_servico():
    from google.oauth2 import service_account
    try:
        info = json.loads(config.GADS_SERVICE_ACCOUNT_JSON)
        return service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/adwords"])
    except Exception:
        # não repassa o erro original: ele poderia mostrar pedaços da chave no log
        raise ValueError("GADS_SERVICE_ACCOUNT_JSON inválida: cole o conteúdo inteiro do arquivo .json") from None


def cliente():
    global _cliente
    if _cliente is None:
        from google.ads.googleads.client import GoogleAdsClient
        if config.GADS_SERVICE_ACCOUNT_JSON:
            _cliente = GoogleAdsClient(credentials=_credencial_servico(), use_proto_plus=True,
                                       login_customer_id=config.GADS_LOGIN_CUSTOMER_ID or None)
            return _cliente
        cfg = {"developer_token": config.GADS_DEVELOPER_TOKEN, "client_id": config.GADS_CLIENT_ID,
               "client_secret": config.GADS_CLIENT_SECRET, "refresh_token": config.GADS_REFRESH_TOKEN,
               "use_proto_plus": True}
        if config.GADS_LOGIN_CUSTOMER_ID:
            cfg["login_customer_id"] = config.GADS_LOGIN_CUSTOMER_ID
        _cliente = GoogleAdsClient.load_from_dict(cfg)
    return _cliente


def _conta(empresa: str) -> str:
    cid = config.CONTAS_ADS.get((empresa or "").upper())
    if not cid:
        raise ValueError(f"conta do Google Ads da empresa {empresa} não configurada")
    return cid


def _query(empresa: str, gaql: str) -> list:
    svc = cliente().get_service("GoogleAdsService")
    return list(svc.search(customer_id=_conta(empresa), query=gaql))


def _r(micros) -> float:
    return round((micros or 0) / 1_000_000, 2)


# ------------------------------------------------------------------ leitura
def desempenho(empresa: str, periodo: str = "LAST_7_DAYS") -> dict:
    gaql = f"""SELECT campaign.id, campaign.name, campaign.status, campaign.advertising_channel_type,
               campaign_budget.id, campaign_budget.amount_micros, campaign_budget.explicitly_shared,
               metrics.cost_micros, metrics.clicks, metrics.impressions, metrics.conversions,
               metrics.phone_calls, metrics.interactions
               FROM campaign WHERE segments.date DURING {periodo} AND campaign.status != 'REMOVED'"""
    camps = []
    for r in _query(empresa, gaql):
        custo, conv = _r(r.metrics.cost_micros), round(r.metrics.conversions, 1)
        camps.append({"campanha_id": r.campaign.id, "nome": r.campaign.name, "status": r.campaign.status.name,
                      "tipo": r.campaign.advertising_channel_type.name,
                      "verba_diaria": _r(r.campaign_budget.amount_micros), "verba_compartilhada": r.campaign_budget.explicitly_shared,
                      "custo": custo, "cliques": r.metrics.clicks, "impressoes": r.metrics.impressions,
                      "conversoes": conv, "ligacoes": r.metrics.phone_calls,
                      "custo_por_conversao": round(custo / conv, 2) if conv else None})
    total = round(sum(c["custo"] for c in camps), 2)
    return {"empresa": empresa, "periodo": periodo, "custo_total": total,
            "conversoes_total": round(sum(c["conversoes"] for c in camps), 1), "campanhas": camps}


def termos_pesquisa(empresa: str, periodo: str = "LAST_7_DAYS", limite: int = 150) -> list:
    gaql = f"""SELECT search_term_view.search_term, campaign.id, campaign.name, ad_group.id, ad_group.name,
               metrics.cost_micros, metrics.clicks, metrics.impressions, metrics.conversions
               FROM search_term_view WHERE segments.date DURING {periodo}
               ORDER BY metrics.cost_micros DESC LIMIT {int(limite)}"""
    return [{"termo": r.search_term_view.search_term, "campanha_id": r.campaign.id, "campanha": r.campaign.name,
             "grupo_id": r.ad_group.id, "grupo": r.ad_group.name, "custo": _r(r.metrics.cost_micros),
             "cliques": r.metrics.clicks, "impressoes": r.metrics.impressions,
             "conversoes": round(r.metrics.conversions, 1)} for r in _query(empresa, gaql)]


def palavras_chave(empresa: str, periodo: str = "LAST_7_DAYS") -> list:
    gaql = f"""SELECT ad_group_criterion.criterion_id, ad_group_criterion.keyword.text,
               ad_group_criterion.keyword.match_type, ad_group_criterion.status, ad_group.id, campaign.name,
               metrics.cost_micros, metrics.clicks, metrics.conversions
               FROM keyword_view WHERE segments.date DURING {periodo} AND ad_group_criterion.status != 'REMOVED'
               ORDER BY metrics.cost_micros DESC LIMIT 150"""
    return [{"criterio_id": r.ad_group_criterion.criterion_id, "palavra": r.ad_group_criterion.keyword.text,
             "correspondencia": r.ad_group_criterion.keyword.match_type.name, "status": r.ad_group_criterion.status.name,
             "grupo_id": r.ad_group.id, "campanha": r.campaign.name, "custo": _r(r.metrics.cost_micros),
             "cliques": r.metrics.clicks, "conversoes": round(r.metrics.conversions, 1)} for r in _query(empresa, gaql)]


def por_hora_e_dia(empresa: str) -> list:
    gaql = """SELECT segments.day_of_week, segments.hour, metrics.cost_micros, metrics.clicks, metrics.conversions
              FROM campaign WHERE segments.date DURING LAST_30_DAYS"""
    agg = {}
    for r in _query(empresa, gaql):
        k = (r.segments.day_of_week.name, r.segments.hour)
        a = agg.setdefault(k, [0, 0, 0.0])
        a[0] += r.metrics.cost_micros; a[1] += r.metrics.clicks; a[2] += r.metrics.conversions
    return sorted([{"dia": k[0], "hora": k[1], "custo": _r(v[0]), "cliques": v[1], "conversoes": round(v[2], 1)}
                   for k, v in agg.items()], key=lambda x: -x["custo"])[:60]


def testar_acesso() -> dict:
    """Leitura simples em cada conta, para conferir no log se a ligação funciona."""
    res = {}
    for empresa in config.CONTAS_ADS:
        try:
            n = len(_query(empresa, "SELECT campaign.id FROM campaign WHERE campaign.status != 'REMOVED'"))
            res[empresa] = f"OK ({n} campanhas)"
        except Exception as ex:
            res[empresa] = f"ERRO: {str(ex)[:400]}"
    return res


# ------------------------------------------------------------------ travas
MAX_NEGATIVAS_POR_DIA = 60   # negativar é de baixo risco: tem limite próprio e não gasta o limite das outras ações


def _acoes_hoje(negativas: bool = False) -> int:
    return len([a for a in db.acoes_de(hoje()) if a["plataforma"] == "google_ads" and a["tipo"] != "verba_inicial"
                and (a["tipo"] == "negativar") == negativas])


def _checar_limite(negativa: bool = False):
    if config.GADS_SOMENTE_LEITURA:
        raise PermissionError("modo só leitura: nada foi alterado; coloque como sugestão no relatório")
    if negativa:
        if _acoes_hoje(True) >= MAX_NEGATIVAS_POR_DIA:
            raise PermissionError(f"limite de {MAX_NEGATIVAS_POR_DIA} negativas por dia atingido")
    elif _acoes_hoje() >= config.MAX_ACOES_POR_DIA:
        raise PermissionError(f"limite de {config.MAX_ACOES_POR_DIA} ações por dia atingido (negativas não contam)")


def _total_verba(empresa: str) -> float:
    d = desempenho(empresa, "TODAY")
    return round(sum(c["verba_diaria"] for c in d["campanhas"] if c["status"] == "ENABLED"), 2)


def verba_inicial_do_dia(empresa: str) -> float:
    r = [a for a in db.acoes_de(hoje(), empresa) if a["tipo"] == "verba_inicial"]
    if r:
        import json
        return json.loads(r[0]["resultado"])["total"]
    total = _total_verba(empresa)
    db.registrar_acao(hoje(), empresa, "google_ads", "verba_inicial", {}, {"total": total})
    return total


# ------------------------------------------------------------------ ações
def negativar_termo(empresa: str, campanha_id: int, termo: str, correspondencia: str = "PHRASE") -> dict:
    _checar_limite(negativa=True)
    c = cliente()
    op = c.get_type("CampaignCriterionOperation")
    crit = op.create
    crit.campaign = c.get_service("CampaignService").campaign_path(_conta(empresa), campanha_id)
    crit.negative = True
    crit.keyword.text = termo.strip().lower()
    crit.keyword.match_type = getattr(c.enums.KeywordMatchTypeEnum, correspondencia.upper())
    resp = c.get_service("CampaignCriterionService").mutate_campaign_criteria(customer_id=_conta(empresa), operations=[op])
    res = {"ok": True, "recurso": resp.results[0].resource_name}
    db.registrar_acao(hoje(), empresa, "google_ads", "negativar", {"campanha_id": campanha_id, "termo": termo, "corresp": correspondencia}, res)
    return res


def adicionar_palavra(empresa: str, grupo_id: int, palavra: str, correspondencia: str = "PHRASE") -> dict:
    _checar_limite()
    c = cliente()
    op = c.get_type("AdGroupCriterionOperation")
    crit = op.create
    crit.ad_group = c.get_service("AdGroupService").ad_group_path(_conta(empresa), grupo_id)
    crit.status = c.enums.AdGroupCriterionStatusEnum.ENABLED
    crit.keyword.text = palavra.strip().lower()
    crit.keyword.match_type = getattr(c.enums.KeywordMatchTypeEnum, correspondencia.upper())
    resp = c.get_service("AdGroupCriterionService").mutate_ad_group_criteria(customer_id=_conta(empresa), operations=[op])
    res = {"ok": True, "recurso": resp.results[0].resource_name}
    db.registrar_acao(hoje(), empresa, "google_ads", "adicionar_palavra", {"grupo_id": grupo_id, "palavra": palavra, "corresp": correspondencia}, res)
    return res


def pausar_palavra(empresa: str, grupo_id: int, criterio_id: int) -> dict:
    _checar_limite()
    c = cliente()
    op = c.get_type("AdGroupCriterionOperation")
    op.update.resource_name = c.get_service("AdGroupCriterionService").ad_group_criterion_path(_conta(empresa), grupo_id, criterio_id)
    op.update.status = c.enums.AdGroupCriterionStatusEnum.PAUSED
    op.update_mask.paths.append("status")
    resp = c.get_service("AdGroupCriterionService").mutate_ad_group_criteria(customer_id=_conta(empresa), operations=[op])
    res = {"ok": True, "recurso": resp.results[0].resource_name}
    db.registrar_acao(hoje(), empresa, "google_ads", "pausar_palavra", {"grupo_id": grupo_id, "criterio_id": criterio_id}, res)
    return res


def alterar_verba(empresa: str, campanha_id: int, nova_verba: float) -> dict:
    """Muda a verba diária de uma campanha, respeitando as travas (por campanha e teto da conta)."""
    _checar_limite()
    inicial = verba_inicial_do_dia(empresa)
    camps = {c["campanha_id"]: c for c in desempenho(empresa, "TODAY")["campanhas"]}
    camp = camps.get(int(campanha_id))
    if not camp:
        raise ValueError("campanha não encontrada")
    if camp["verba_compartilhada"]:
        raise PermissionError("verba compartilhada entre campanhas: não altero sozinho")
    atual, nova = camp["verba_diaria"], round(float(nova_verba), 2)
    if nova > atual * (1 + config.MAX_AUMENTO_VERBA_PCT / 100) + 0.01:
        raise PermissionError(f"aumento maior que {config.MAX_AUMENTO_VERBA_PCT:.0f}% num dia (atual R$ {atual})")
    if nova < atual * (1 - config.MAX_REDUCAO_VERBA_PCT / 100) - 0.01:
        raise PermissionError(f"redução maior que {config.MAX_REDUCAO_VERBA_PCT:.0f}% num dia (atual R$ {atual})")
    total_atual = sum(c["verba_diaria"] for c in camps.values() if c["status"] == "ENABLED")
    novo_total = round(total_atual - atual + nova, 2)
    teto = config.TETO_DIARIO.get(empresa.upper()) or inicial
    if nova > atual and novo_total > teto + 0.01:
        raise PermissionError(f"passaria do teto diário da conta (R$ {teto}); tire verba de outra campanha antes")
    c = cliente()
    budget = _query(empresa, f"SELECT campaign_budget.resource_name FROM campaign WHERE campaign.id = {int(campanha_id)}")[0]
    op = c.get_type("CampaignBudgetOperation")
    op.update.resource_name = budget.campaign_budget.resource_name
    op.update.amount_micros = int(round(nova * 1_000_000 / 10_000)) * 10_000
    op.update_mask.paths.append("amount_micros")
    c.get_service("CampaignBudgetService").mutate_campaign_budgets(customer_id=_conta(empresa), operations=[op])
    res = {"ok": True, "campanha": camp["nome"], "de": atual, "para": nova, "total_conta": novo_total, "teto": teto}
    db.registrar_acao(hoje(), empresa, "google_ads", "alterar_verba", {"campanha_id": campanha_id, "nova": nova}, res)
    return res


def mudar_status_campanha(empresa: str, campanha_id: int, ativar: bool, motivo: str = "") -> dict:
    """Pausa ou reativa uma campanha inteira. Só por ordem do dono (o gerente confere isso).
    Não gasta o limite de ações do dia, mas respeita o modo só leitura."""
    if config.GADS_SOMENTE_LEITURA:
        raise PermissionError("modo só leitura: nada foi alterado")
    c = cliente()
    op = c.get_type("CampaignOperation")
    op.update.resource_name = c.get_service("CampaignService").campaign_path(_conta(empresa), int(campanha_id))
    op.update.status = c.enums.CampaignStatusEnum.ENABLED if ativar else c.enums.CampaignStatusEnum.PAUSED
    op.update_mask.paths.append("status")
    c.get_service("CampaignService").mutate_campaigns(customer_id=_conta(empresa), operations=[op])
    res = {"ok": True, "campanha_id": int(campanha_id), "status": "ATIVA" if ativar else "PAUSADA"}
    db.registrar_acao(hoje(), empresa, "google_ads", "ativar_campanha" if ativar else "pausar_campanha",
                      {"campanha_id": int(campanha_id), "motivo": motivo}, res)
    return res
