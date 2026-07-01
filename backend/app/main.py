from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from app.services.background_live_poller import background_live_poller

from app.api.routes import (
    admin_router,
    agent_router,
    auth_router,
    accounts_router,
    boss_log_router,
    categories_router,
    character_category_config_router,
    character_registry_router,
    character_transitions_router,
    characters_router,
    dashboard_router,
    downloads_router,
    events_router,
    offattack_router,
    settings_router,
    storage_profiles_router,
)

from app.core.config import APP_NAME, APP_VERSION, CORS_ORIGINS, IS_PRODUCTION
import app.models  # noqa: F401

import os

BACKGROUND_LIVE_POLLER_ENABLED = os.environ.get(
    "BACKGROUND_LIVE_POLLER_ENABLED", "false"
).strip().lower() in {"1", "true", "yes", "sim"}


def _bootstrap_owner() -> None:
    """Garante o acesso admin do dono (idempotente).

    Usa OWNER_NAME (apelido) + OWNER_LOGIN_CODE (código). No arranque:
    - se não existir um acesso com esse apelido, CRIA um admin com esse código;
    - se já existir, garante is_admin/is_active e ATUALIZA o código para o atual.
    Assim o dono sempre consegue entrar, mesmo em banco vazio.
    """
    from app.core.config import OWNER_CLAIM_EMAIL, OWNER_NAME, OWNER_LOGIN_CODE
    from app.core.database import SessionLocal
    from app.core.security import hash_password
    from app.models.account import Account
    from app.models.character import Character
    from app.models.user import User
    from sqlalchemy import func

    if not OWNER_NAME or not OWNER_LOGIN_CODE:
        print(
            "[bootstrap] dono NAO provisionado: defina OWNER_NAME e OWNER_LOGIN_CODE "
            f"(OWNER_NAME presente={bool(OWNER_NAME)}, OWNER_LOGIN_CODE presente={bool(OWNER_LOGIN_CODE)})",
            flush=True,
        )
        return

    db = SessionLocal()
    try:
        # ── Reivindicação (uma vez): faz OWNER_NAME assumir a linha que já tem os dados,
        # identificada por OWNER_CLAIM_EMAIL. Nenhum dado é movido.
        if OWNER_CLAIM_EMAIL:
            claimed = db.query(User).filter(func.lower(User.email) == OWNER_CLAIM_EMAIL).first()
            if claimed is not None:
                dup = db.query(User).filter(func.lower(User.login_name) == OWNER_NAME.lower()).first()
                if dup is not None and dup.id != claimed.id:
                    dup_chars = db.query(func.count(Character.id)).filter(Character.user_id == dup.id).scalar() or 0
                    dup_accs = db.query(func.count(Account.id)).filter(Account.user_id == dup.id).scalar() or 0
                    if dup_chars == 0 and dup_accs == 0:
                        db.delete(dup)
                    else:
                        dup.login_name = None
                        db.add(dup)
                    db.flush()
                claimed.login_name = OWNER_NAME
                claimed.hashed_password = hash_password(OWNER_LOGIN_CODE)
                claimed.is_admin = True
                claimed.is_active = True
                db.add(claimed)
                db.commit()
                print(f"[bootstrap] dados reivindicados: apelido={OWNER_NAME!r} (de {OWNER_CLAIM_EMAIL!r})", flush=True)
                return
            print(f"[bootstrap] OWNER_CLAIM_EMAIL {OWNER_CLAIM_EMAIL!r} nao encontrado — seguindo normal", flush=True)

        owner = db.query(User).filter(func.lower(User.login_name) == OWNER_NAME.lower()).first()
        if owner is None:
            owner = User(
                login_name=OWNER_NAME,
                hashed_password=hash_password(OWNER_LOGIN_CODE),
                is_admin=True,
                is_active=True,
            )
            db.add(owner)
            action = "criado"
        else:
            owner.is_admin = True
            owner.is_active = True
            owner.hashed_password = hash_password(OWNER_LOGIN_CODE)
            db.add(owner)
            action = "atualizado"
        db.commit()
        print(f"[bootstrap] dono {action}: apelido={OWNER_NAME!r}", flush=True)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _bootstrap_owner()
    if BACKGROUND_LIVE_POLLER_ENABLED:
        await background_live_poller.start()
    try:
        yield
    finally:
        if BACKGROUND_LIVE_POLLER_ENABLED:
            await background_live_poller.stop()


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
    lifespan=lifespan,
)

# Em produção: lista explícita de métodos e headers usados pela API.
# Em dev: wildcard mantém compatibilidade com ferramentas como Swagger UI e curl.
_CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] if IS_PRODUCTION else ["*"]
_CORS_HEADERS = ["Authorization", "Content-Type", "X-CSRF-Token"] if IS_PRODUCTION else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=_CORS_METHODS,
    allow_headers=_CORS_HEADERS,
)

app.include_router(admin_router)
app.include_router(agent_router)
app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(boss_log_router)
app.include_router(categories_router)
app.include_router(character_category_config_router)
app.include_router(character_registry_router)
app.include_router(character_transitions_router)
app.include_router(characters_router)
app.include_router(dashboard_router)
app.include_router(downloads_router)
app.include_router(events_router)
app.include_router(offattack_router)
app.include_router(settings_router)
app.include_router(storage_profiles_router)


FRONTEND_DIST_DIR = Path(__file__).resolve().parents[1].parent / "frontend" / "dist"
FRONTEND_ASSETS_DIR = FRONTEND_DIST_DIR / "assets"

if FRONTEND_ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_ASSETS_DIR), name="frontend-assets")


def health_payload():
    return {
        "name": APP_NAME,
        "version": APP_VERSION,
        "docs": None if IS_PRODUCTION else "/docs",
        "status": "ok",
    }


@app.get("/health")
def health():
    return health_payload()


@app.get("/")
def root():
    index_file = FRONTEND_DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return health_payload()


if FRONTEND_DIST_DIR.exists():
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        # Rotas de documentação desabilitadas em produção — retorna 404 explícito
        # para não vazar nome/versão da API via health_payload.
        if full_path.startswith(("docs", "openapi.json", "redoc")):
            if IS_PRODUCTION:
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            return health_payload()

        file_path = FRONTEND_DIST_DIR / full_path
        if file_path.is_file():
            return FileResponse(file_path)

        index_file = FRONTEND_DIST_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)

        return {
            "name": APP_NAME,
            "version": APP_VERSION,
            "docs": None if IS_PRODUCTION else "/docs",
            "status": "frontend_build_not_found",
        }
