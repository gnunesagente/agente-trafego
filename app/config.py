"""Configuração do Agente de Tráfego (tudo por variáveis de ambiente; nunca coloque chaves no código)."""
import os


def _f(nome, padrao=None):
    v = os.getenv(nome)
    return float(v) if v not in (None, "") else padrao


# --- Claude ---
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-6")

# --- WhatsApp (coexistência: só LEITURA das conversas dos dois números) ---
WA_VERIFY_TOKEN = os.getenv("WA_VERIFY_TOKEN", "")
WA_APP_SECRET = os.getenv("WA_APP_SECRET", "")
WA_TOKEN = os.getenv("WA_TOKEN", "")                    # para baixar áudio/foto (opcional)
WA_API_VERSION = os.getenv("WA_API_VERSION", "v21.0")
META_APP_ID = os.getenv("META_APP_ID", "1169571992521009")     # app MN Marketing (Meta)
WA_CONFIG_ID = os.getenv("WA_CONFIG_ID", "1500042818137927")               # configuração do cadastro incorporado (coexistência)
# phone_number_id de cada empresa → nome. Ex.: 123456:RENAN,789012:GNUNES
NUMEROS = {}
for item in os.getenv("WA_NUMEROS", "").split(","):
    if ":" in item:
        pid, emp = item.split(":", 1)
        NUMEROS[pid.strip()] = emp.strip().upper()

# --- Google Ads API ---
# Jeito atual: conta de serviço (conteúdo inteiro do arquivo .json, guardado só no Railway).
GADS_SERVICE_ACCOUNT_JSON = os.getenv("GADS_SERVICE_ACCOUNT_JSON", "").strip()
# Começa em SÓ LEITURA. Para liberar mudanças nas campanhas: GADS_SOMENTE_LEITURA=nao
GADS_SOMENTE_LEITURA = os.getenv("GADS_SOMENTE_LEITURA", "sim").strip().lower() not in ("nao", "não", "false", "0")
# Jeito antigo (OAuth + chave de desenvolvedor), mantido só por compatibilidade:
GADS_DEVELOPER_TOKEN = os.getenv("GADS_DEVELOPER_TOKEN", "")
GADS_CLIENT_ID = os.getenv("GADS_CLIENT_ID", "")
GADS_CLIENT_SECRET = os.getenv("GADS_CLIENT_SECRET", "")
GADS_REFRESH_TOKEN = os.getenv("GADS_REFRESH_TOKEN", "")
GADS_LOGIN_CUSTOMER_ID = os.getenv("GADS_LOGIN_CUSTOMER_ID", "").replace("-", "")   # conta MCC
# contas: RENAN:1234567890,GNUNES:0987654321
CONTAS_ADS = {}
for item in os.getenv("GADS_CONTAS", "").split(","):
    if ":" in item:
        emp, cid = item.split(":", 1)
        CONTAS_ADS[emp.strip().upper()] = cid.strip().replace("-", "")

# --- Meta Ads (Facebook/Instagram) — opcional ---
META_ADS_TOKEN = os.getenv("META_ADS_TOKEN", "")
CONTAS_META = {}
for item in os.getenv("META_CONTAS", "").split(","):
    if ":" in item:
        emp, cid = item.split(":", 1)
        CONTAS_META[emp.strip().upper()] = cid.strip() if cid.strip().startswith("act_") else "act_" + cid.strip()

# --- Travas de segurança (o agente age sozinho, mas dentro destes limites) ---
MAX_AUMENTO_VERBA_PCT = _f("MAX_AUMENTO_VERBA_PCT", 20.0)      # por campanha, por dia
MAX_REDUCAO_VERBA_PCT = _f("MAX_REDUCAO_VERBA_PCT", 50.0)
# teto de verba diária somada de cada conta (R$). Vazio = nunca passar do total atual de hoje.
TETO_DIARIO = {"RENAN": _f("TETO_DIARIO_RENAN"), "GNUNES": _f("TETO_DIARIO_GNUNES")}
MAX_ACOES_POR_DIA = int(_f("MAX_ACOES_POR_DIA", 15))

# --- E-mail do relatório ---
EMAIL_PARA = os.getenv("EMAIL_PARA", "areiaepedrametro@hotmail.com")
EMAIL_COPIA = os.getenv("EMAIL_COPIA", "gnunesareiaepedra@gmail.com")   # G NUNES (Anderson acompanha)
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
EMAIL_DE = os.getenv("EMAIL_DE", "Marketing Grupo MN <onboarding@resend.dev>")
# PAUSA da equipe (dono em 31/12/2026: a empresa só volta segunda 04/01). Só sai o 1º post do marketing durante a pausa.
PAUSA_ATE = os.getenv("PAUSA_ATE", "2027-01-04 06:00")

# VENDEDOR (WhatsApp): modelos aprovados pela Meta para o 1º contato, ex.: "RENAN:apresentacao_renan,GNUNES:apresentacao_gnunes"
VENDEDOR_ATIVO = os.getenv("VENDEDOR_ATIVO", "sim").strip().lower() in ("sim", "true", "1")
VENDEDOR_MODELO = {k.strip().upper(): v.strip() for k, v in (x.split(":", 1) for x in os.getenv("VENDEDOR_MODELO", "").split(",") if ":" in x)}
VENDEDOR_LIMITE_DIA = int(os.getenv("VENDEDOR_LIMITE_DIA", "15"))    # contatos novos por dia em cada número

# Respostas por e-mail: as respostas vão para esta caixa (Gmail da G NUNES) e o agente lê por IMAP
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_USER = os.getenv("IMAP_USER", "gnunesareiaepedra@gmail.com")
IMAP_SENHA = os.getenv("IMAP_SENHA", "").replace(" ", "")        # senha de app do Google (16 letras)
EMAIL_RESPONDER_PARA = os.getenv("EMAIL_RESPONDER_PARA", IMAP_USER if IMAP_SENHA else "")
DONO_EMAILS = [e.strip().lower() for e in os.getenv("DONO_EMAILS", "areiaepedrametro@hotmail.com,gnunesareiaepedra@gmail.com,renan_marchesini@hotmail.com").split(",") if "@" in e]
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(_f("SMTP_PORT", 587))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")

# --- Marketing (tendências + criação com o Seu Tonico) ---
MK_ATIVO = os.getenv("MK_ATIVO", "sim").strip().lower() in ("sim", "true", "1")
# dono em 31/12/2026: "tudo sozinho" (escolhem o personagem, aprovam as ideias e publicam 1 post por dia, só avisando por e-mail)
MK_AUTONOMO = os.getenv("MK_AUTONOMO", "sim").strip().lower() in ("sim", "true", "1")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()       # sem ela, só o agente de tendências funciona
GEMINI_MODELO_IMAGEM = os.getenv("GEMINI_MODELO_IMAGEM", "gemini-nano-banana-2.1")
GEMINI_MODELO_VIDEO = os.getenv("GEMINI_MODELO_VIDEO", "gemini-omni-1.2-flash")
MK_TETO_USD_MES = _f("MK_TETO_USD_MES", 10.0)
MK_PASTA = os.getenv("MK_PASTA", "/data/marketing")
URL_PUBLICA = os.getenv("URL_PUBLICA") or "https://" + os.getenv("RAILWAY_PUBLIC_DOMAIN", "agente-trafego-production.up.railway.app")

# --- Publicação no Facebook e Instagram da MN (só o que o dono liberar) ---
META_TOKEN = os.getenv("META_TOKEN", "").strip()               # chave do usuário agente-marketing, guardada só no Railway
META_PAGINA_ID = os.getenv("META_PAGINA_ID", "102733896078764")
META_INSTAGRAM_ID = os.getenv("META_INSTAGRAM_ID", "17841474545043552")
META_POSTAGEM = os.getenv("META_POSTAGEM", "sim").strip().lower() in ("sim", "true", "1")    # começa desligada

# --- Gerente (confere e cobra os outros agentes) ---
URL_FINANCEIRO = os.getenv("URL_FINANCEIRO", "https://web-production-f718f9c9.up.railway.app")
# lembretes: AAAA-MM-DD|texto, separados por ;
LEMBRETES = [x for x in os.getenv("LEMBRETES", "2027-01-18|Assinar um plano no Railway: o período de teste acaba no fim de janeiro e os agentes podem parar.;2027-02-18|Gerar outra chave da Meta para as postagens: a atual vale 60 dias e vence por volta de 1º de março.").split(";") if "|" in x]

# --- Geral ---
DB_PATH = os.getenv("DB_PATH", "/data/trafego.db")
TZ = os.getenv("TZ_AGENDA", "America/Sao_Paulo")
HORA_RELATORIO = int(_f("HORA_RELATORIO", 7))
MINUTO_RELATORIO = int(_f("MINUTO_RELATORIO", 30))
