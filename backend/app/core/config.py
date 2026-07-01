import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Onde fica o binario do agente (Dashboard.exe) servido na aba Download. Em
# producao aponte para um Volume persistente do Railway (ex.: /data/downloads),
# senao o arquivo some a cada redeploy (filesystem efemero). Default local: data/.
AGENT_DOWNLOAD_DIR = Path(
    os.environ.get("AGENT_DOWNLOAD_DIR", str(DATA_DIR / "downloads"))
)
try:
    # Nao-fatal: se o diretorio (ex.: Volume Railway) nao for gravavel agora, o app
    # ainda sobe; o upload trata o erro de permissao com mensagem clara.
    AGENT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

ENVIRONMENT = os.environ.get("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT == "production"
_DATABASE_URL_RAW = os.environ.get("DATABASE_URL")
_PORT_RAW = os.environ.get("PORT")
_USES_EXTERNAL_DATABASE = bool(
    _DATABASE_URL_RAW
    and not _DATABASE_URL_RAW.startswith(("sqlite://", "sqlite:"))
)
IS_CLOUD_DEPLOY = any(
    os.environ.get(name)
    for name in (
        "RAILWAY_ENVIRONMENT",
        "RAILWAY_PROJECT_ID",
        "RAILWAY_SERVICE_ID",
        "RENDER",
        "FLY_APP_NAME",
        "K_SERVICE",
        "WEBSITE_SITE_NAME",
        "DYNO",
    )
)
IS_CLOUD_DEPLOY = IS_CLOUD_DEPLOY or _USES_EXTERNAL_DATABASE or bool(_PORT_RAW and _DATABASE_URL_RAW)
REQUIRE_SECURE_CONFIG = IS_PRODUCTION or IS_CLOUD_DEPLOY

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    f"sqlite:///{(DATA_DIR / 'megamu_manager.db').as_posix()}",
)
DATABASE_POOL_SIZE = int(os.environ.get("DATABASE_POOL_SIZE", "3"))
DATABASE_MAX_OVERFLOW = int(os.environ.get("DATABASE_MAX_OVERFLOW", "2"))
DATABASE_POOL_TIMEOUT = int(os.environ.get("DATABASE_POOL_TIMEOUT", "10"))
DATABASE_POOL_RECYCLE = int(os.environ.get("DATABASE_POOL_RECYCLE", "1800"))

# Sentinel explícito — impossível confundir com chave real
_SECRET_KEY_DEFAULT = "__DEV_ONLY_INSECURE_DO_NOT_USE_IN_PRODUCTION__"

SECRET_KEY = os.environ.get("SECRET_KEY", _SECRET_KEY_DEFAULT)
# DATA_ENCRYPTION_KEY NÃO tem fallback para SECRET_KEY fora do ambiente local —
# em produção/cloud as duas chaves devem ser definidas explicitamente e ser distintas.
DATA_ENCRYPTION_KEY = os.environ.get("DATA_ENCRYPTION_KEY") or (
    SECRET_KEY if not REQUIRE_SECURE_CONFIG else ""
)
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.environ.get("REFRESH_TOKEN_EXPIRE_DAYS", "30"))
MAX_BACKUP_UPLOAD_BYTES = int(os.environ.get("MAX_BACKUP_UPLOAD_BYTES", str(5 * 1024 * 1024)))

# Bootstrap do dono: no arranque (ver app/main.py), garante um acesso admin com
# apelido OWNER_NAME e código OWNER_LOGIN_CODE — cria se não existir, ou atualiza
# o código se já existir. É assim que o dono entra no sistema.
OWNER_NAME = os.environ.get("OWNER_NAME", "").strip()
# .strip() evita falha de login por espaço/quebra de linha acidental no valor da variável.
OWNER_LOGIN_CODE = os.environ.get("OWNER_LOGIN_CODE", "").strip()
# Uso temporário (uma vez): faz o login OWNER_NAME assumir a linha que já tem os dados,
# identificada por este e-mail (do tempo do Supabase). Remover após consolidar.
OWNER_CLAIM_EMAIL = os.environ.get("OWNER_CLAIM_EMAIL", "").strip().lower()

_cors_raw = os.environ.get("CORS_ORIGINS")
if _cors_raw:
    CORS_ORIGINS = [origin.strip() for origin in _cors_raw.split(",") if origin.strip()]
else:
    CORS_ORIGINS = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]

APP_NAME = "Dashboard API"
APP_VERSION = "0.5.0"

MEGAMU_CONFIG_FILE = Path.home() / "AppData" / "Local" / "Programs" / "MEGAMU" / "config.ini"
MEGAMU_DASHBOARD_URL = os.environ.get(
    "MEGAMU_DASHBOARD_URL",
    "https://dashboard.megamu.net/dashboard-s14/data1.4.php",
)
MEGAMU_DASHBOARD_VERSION = "1.4"
SERVER_DASHBOARD_FETCH_ENABLED = os.environ.get(
    "SERVER_DASHBOARD_FETCH_ENABLED",
    "true",
).strip().lower() in {"1", "true", "yes", "sim"}
LIVE_POLL_INTERVAL_SECONDS = int(os.environ.get("LIVE_POLL_INTERVAL_SECONDS", "5"))
MEGAMU_LIVE_CACHE_SECONDS = int(os.environ.get("MEGAMU_LIVE_CACHE_SECONDS", "5"))
MEGAMU_LIVE_STALE_SECONDS = int(os.environ.get("MEGAMU_LIVE_STALE_SECONDS", "120"))
MEGAMU_DASHBOARD_TIMEOUT_SECONDS = int(os.environ.get("MEGAMU_DASHBOARD_TIMEOUT_SECONDS", "8"))
AGENT_ONLINE_SECONDS = int(os.environ.get("AGENT_ONLINE_SECONDS", "180"))
# Número de proxies reversos confiáveis na frente do backend.
# 0 = confiar apenas no IP direto de conexão (padrão seguro para dev/local).
# 1 = Railway / Render / Render com um load balancer na frente.
# Nunca defina > 0 sem saber exatamente quantos proxies estão à frente.
TRUSTED_PROXY_COUNT = int(os.environ.get("TRUSTED_PROXY_COUNT", "0"))
MEGAMU_EVENTS_URL = os.environ.get("MEGAMU_EVENTS_URL", "https://megamu.net/events.js")
MEGAMU_EVENTS_CACHE_SECONDS = int(os.environ.get("MEGAMU_EVENTS_CACHE_SECONDS", "1800"))
MEGAMU_EVENTS_UTC_OFFSET_HOURS = int(os.environ.get("MEGAMU_EVENTS_UTC_OFFSET_HOURS", "-3"))


def _validate_production_config() -> None:
    errors: list[str] = []

    if not os.environ.get("DATABASE_URL"):
        errors.append("DATABASE_URL é obrigatório em produção.")

    if not os.environ.get("SECRET_KEY") or SECRET_KEY == _SECRET_KEY_DEFAULT:
        errors.append("SECRET_KEY forte é obrigatório em produção (variável não definida ou usa o valor padrão de dev).")
    elif len(SECRET_KEY) < 32:
        errors.append("SECRET_KEY deve ter pelo menos 32 caracteres.")

    if not os.environ.get("DATA_ENCRYPTION_KEY"):
        errors.append("DATA_ENCRYPTION_KEY é obrigatório em produção (não pode usar fallback de SECRET_KEY).")
    elif len(DATA_ENCRYPTION_KEY) < 32:
        errors.append("DATA_ENCRYPTION_KEY deve ter pelo menos 32 caracteres.")
    elif DATA_ENCRYPTION_KEY == SECRET_KEY:
        errors.append("DATA_ENCRYPTION_KEY deve ser diferente de SECRET_KEY em produção.")

    if not os.environ.get("CORS_ORIGINS") or not CORS_ORIGINS:
        errors.append("CORS_ORIGINS deve listar domínios explícitos em produção.")
    elif "*" in CORS_ORIGINS:
        errors.append("CORS_ORIGINS não pode conter '*' em produção.")

    if MEGAMU_DASHBOARD_URL.startswith("http://"):
        errors.append("MEGAMU_DASHBOARD_URL deve usar HTTPS em produção.")

    if errors:
        raise RuntimeError(
            "Startup abortado — configuração insegura detectada:\n"
            + "\n".join(f"  • {e}" for e in errors)
        )


if REQUIRE_SECURE_CONFIG:
    _validate_production_config()
