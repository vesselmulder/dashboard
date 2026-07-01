"""Download do agente (Dashboard.exe) servido na aba Download do site.

O .exe e Windows e e buildado fora do deploy (Railway builda Linux). O dono builda
localmente e faz upload pelo proprio site (somente admin). O arquivo vai para
`AGENT_DOWNLOAD_DIR` (apontar para um Volume Railway em producao). Qualquer pessoa
autenticada/visitante baixa via GET; o /info alimenta a pagina.
"""

import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import AGENT_DOWNLOAD_DIR
from app.core.deps import CurrentUser, require_admin_identity

router = APIRouter(prefix="/downloads", tags=["downloads"])

AGENT_FILE = AGENT_DOWNLOAD_DIR / "Dashboard.exe"
AGENT_META = AGENT_DOWNLOAD_DIR / "agent_version.json"
MAX_BYTES = 200 * 1024 * 1024  # 200 MB de teto


def _read_meta() -> dict:
    try:
        return json.loads(AGENT_META.read_text(encoding="utf-8"))
    except Exception:
        return {}


@router.get("/agent/info")
def agent_info():
    """Metadados do binario atual (para a pagina de download)."""
    if not AGENT_FILE.is_file():
        return {"available": False}
    meta = _read_meta()
    return {
        "available": True,
        "filename": "Dashboard.exe",
        "size": AGENT_FILE.stat().st_size,
        "version": meta.get("version"),
        "sha256": meta.get("sha256"),
        "uploaded_at": meta.get("uploaded_at"),
    }


@router.get("/agent")
def download_agent():
    """Baixa o Dashboard.exe (publico)."""
    if not AGENT_FILE.is_file():
        raise HTTPException(status_code=404, detail="Agente ainda não foi publicado.")
    return FileResponse(
        AGENT_FILE,
        media_type="application/vnd.microsoft.portable-executable",
        filename="Dashboard.exe",
    )


@router.post("/agent")
async def upload_agent(
    file: UploadFile = File(...),
    version: str | None = None,
    _: CurrentUser = Depends(require_admin_identity),
):
    """Publica um novo Dashboard.exe (somente admin)."""
    name = (file.filename or "").lower()
    if not name.endswith(".exe"):
        raise HTTPException(status_code=422, detail="Envie o arquivo .exe do agente.")

    try:
        AGENT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        tmp = AGENT_DOWNLOAD_DIR / "Dashboard.exe.tmp"
        sha = hashlib.sha256()
        size = 0
        with tmp.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    out.close()
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="Arquivo grande demais (máx. 200 MB).")
                sha.update(chunk)
                out.write(chunk)
        tmp.replace(AGENT_FILE)
    except PermissionError:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Sem permissão de escrita em {AGENT_DOWNLOAD_DIR}. No Railway, confira se o Volume "
                "está montado nesse caminho e gravável pelo usuário do container."
            ),
        )
    meta = {
        "version": (version or "").strip() or None,
        "sha256": sha.hexdigest(),
        "size": size,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    AGENT_META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"ok": True, **meta}
