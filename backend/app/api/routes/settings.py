from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.setting import SettingBulkUpdate, SettingRead, SettingUpsert
from app.services.settings_service import settings_service
from app.services.telegram_service import test_telegram

router = APIRouter(prefix="/settings", tags=["settings"])


class TelegramTestRequest(BaseModel):
    bot_token: str
    chat_id: str


@router.get("", response_model=list[SettingRead])
def list_settings(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return settings_service.get_multi(db, user_id=current_user.id, skip=skip, limit=limit)


@router.get("/{setting_key}", response_model=SettingRead)
def get_setting(
    setting_key: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = settings_service.get_by_key(db, setting_key, current_user.id)
    if item is None:
        raise HTTPException(status_code=404, detail="Configuração não encontrada")
    return item


@router.put("/{setting_key}", response_model=SettingRead)
def upsert_setting(
    setting_key: str,
    payload: SettingUpsert,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return settings_service.upsert(db, setting_key, payload.valor, current_user.id)


@router.put("", response_model=list[SettingRead])
def bulk_update_settings(
    payload: SettingBulkUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return settings_service.bulk_upsert(db, payload.entries, current_user.id)


@router.post("/test-telegram")
async def test_telegram_settings(
    payload: TelegramTestRequest,
    current_user: CurrentUser = Depends(get_current_identity),
):
    import httpx
    try:
        await test_telegram(payload.bot_token, payload.chat_id)
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text
        try:
            import json
            parsed = json.loads(detail)
            detail = parsed.get("description", detail)
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=detail)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}
