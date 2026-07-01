from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.character import CharacterCreate, CharacterRead, CharacterUpdate
from app.services.accounts_service import accounts_service
from app.services.characters_service import characters_service
from app.services.dashboard_service import dashboard_service

router = APIRouter(prefix="/characters", tags=["characters"])


@router.get("", response_model=list[CharacterRead])
def list_characters(
    skip: int = 0,
    limit: int = 100,
    account_id: int | None = Query(default=None),
    classe: str | None = Query(default=None),
    status_geral: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return characters_service.get_multi(
        db,
        user_id=current_user.id,
        skip=skip,
        limit=limit,
        account_id=account_id,
        classe=classe,
        status_geral=status_geral,
    )


@router.post("", response_model=CharacterRead, status_code=status.HTTP_201_CREATED)
def create_character(
    payload: CharacterCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, payload.account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    existing_character = characters_service.get_by_account_id(db, payload.account_id, current_user.id)
    if existing_character:
        raise HTTPException(status_code=409, detail="Esta conta já está vinculada a um personagem")
    result = characters_service.create(db, payload.model_dump(), current_user.id)
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.get("/{character_id}", response_model=CharacterRead)
def get_character(
    character_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = characters_service.get(db, character_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    return item


@router.put("/{character_id}", response_model=CharacterRead)
def update_character(
    character_id: int,
    payload: CharacterUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = characters_service.get(db, character_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    if payload.account_id is not None:
        account = accounts_service.get(db, payload.account_id, current_user.id)
        if not account:
            raise HTTPException(status_code=404, detail="Conta não encontrada")
        if payload.account_id != item.account_id:
            existing_character = characters_service.get_by_account_id(db, payload.account_id, current_user.id)
            if existing_character and existing_character.id != item.id:
                raise HTTPException(status_code=409, detail="Esta conta já está vinculada a um personagem")
    result = characters_service.update(db, item, payload.model_dump(exclude_unset=True))
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_character(
    character_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = characters_service.remove(db, character_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    dashboard_service.invalidate_live_cache(current_user.id)
    return None
