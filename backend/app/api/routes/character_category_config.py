from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.character_category_config import (
    CharacterCategoryConfigCreate,
    CharacterCategoryConfigRead,
    CharacterCategoryConfigUpdate,
)
from app.services.categories_service import categories_service
from app.services.character_category_config_service import character_category_config_service
from app.services.characters_service import characters_service

router = APIRouter(prefix="/character-category-config", tags=["character-category-config"])


@router.get("", response_model=list[CharacterCategoryConfigRead])
def list_configs(
    skip: int = 0,
    limit: int = 100,
    character_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return character_category_config_service.get_multi(
        db, skip=skip, limit=limit, character_id=character_id, user_id=current_user.id
    )


@router.post("", response_model=CharacterCategoryConfigRead, status_code=status.HTTP_201_CREATED)
def create_config(
    payload: CharacterCategoryConfigCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    character = characters_service.get(db, payload.character_id, current_user.id)
    if not character:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    category = categories_service.get(db, payload.category_id, current_user.id)
    if not category:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    existing = character_category_config_service.get_by_character_and_category(
        db, character_id=payload.character_id, category_id=payload.category_id
    )
    if existing:
        raise HTTPException(status_code=409, detail="Essa categoria já está vinculada ao personagem")
    return character_category_config_service.create(db, payload.model_dump())


@router.get("/{config_id}", response_model=CharacterCategoryConfigRead)
def get_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = character_category_config_service.get(db, config_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Configuração não encontrada")
    return item


@router.put("/{config_id}", response_model=CharacterCategoryConfigRead)
def update_config(
    config_id: int,
    payload: CharacterCategoryConfigUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = character_category_config_service.get(db, config_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Configuração não encontrada")
    next_character_id = payload.character_id if payload.character_id is not None else item.character_id
    next_category_id = payload.category_id if payload.category_id is not None else item.category_id
    character = characters_service.get(db, next_character_id, current_user.id)
    if not character:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    category = categories_service.get(db, next_category_id, current_user.id)
    if not category:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    existing = character_category_config_service.get_by_character_and_category(
        db,
        character_id=next_character_id,
        category_id=next_category_id,
        exclude_id=config_id,
    )
    if existing:
        raise HTTPException(status_code=409, detail="Essa categoria já está vinculada ao personagem")
    return character_category_config_service.update(db, item, payload.model_dump(exclude_unset=True))


@router.delete("/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config(
    config_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = character_category_config_service.remove(db, config_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Configuração não encontrada")
    return None
