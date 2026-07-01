from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.character_registry import CharacterRegistryCreate, CharacterRegistryRead, CharacterRegistrySyncRead, CharacterRegistryUpdate
from app.services.accounts_service import accounts_service
from app.services.character_registry_service import character_registry_service
from app.services.dashboard_service import dashboard_service

router = APIRouter(prefix="/character-registry", tags=["character-registry"])


@router.post("/sync", response_model=CharacterRegistrySyncRead)
def sync_character_registry(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    result = character_registry_service.sync_from_megamu(db, current_user.id)
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.get("", response_model=list[CharacterRegistryRead])
def list_character_registry(
    skip: int = 0,
    limit: int = 1000,
    search: str | None = Query(default=None),
    classe: str | None = Query(default=None),
    status_geral: str | None = Query(default=None),
    vip_ativo: bool | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return character_registry_service.get_multi(
        db,
        user_id=current_user.id,
        skip=skip,
        limit=limit,
        search=search,
        classe=classe,
        status_geral=status_geral,
        vip_ativo=vip_ativo,
    )


@router.post("", response_model=CharacterRegistryRead, status_code=status.HTTP_201_CREATED)
def create_character_registry(
    payload: CharacterRegistryCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    existing_account = accounts_service.get_by_login(db, payload.login, current_user.id)
    if existing_account:
        result = character_registry_service.create_for_account(
            db, existing_account, payload.model_dump(), current_user.id
        )
    else:
        result = character_registry_service.create(db, payload.model_dump(), current_user.id)
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.get("/{character_id}", response_model=CharacterRegistryRead)
def get_character_registry(
    character_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = character_registry_service.get(db, character_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Cadastro não encontrado")
    return item


@router.put("/{character_id}", response_model=CharacterRegistryRead)
def update_character_registry(
    character_id: int,
    payload: CharacterRegistryUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    pair = character_registry_service.get_pair(db, character_id, current_user.id)
    if not pair:
        raise HTTPException(status_code=404, detail="Cadastro não encontrado")

    character, account = pair

    if payload.login and payload.login != account.login:
        existing = accounts_service.get_by_login(db, payload.login, current_user.id)
        if existing:
            raise HTTPException(status_code=409, detail="Ja existe uma conta com esse login")

    result = character_registry_service.update(db, character, account, payload.model_dump(exclude_unset=True))
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_character_registry(
    character_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = character_registry_service.remove(db, character_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Cadastro não encontrado")
    dashboard_service.invalidate_live_cache(current_user.id)
    return None
