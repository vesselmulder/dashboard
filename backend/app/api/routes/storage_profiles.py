from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.storage_profile import StorageProfileCreate, StorageProfileRead, StorageProfileUpdate
from app.services.characters_service import characters_service
from app.services.storage_profiles_service import storage_profiles_service

router = APIRouter(prefix="/storage-profiles", tags=["storage-profiles"])


@router.get("", response_model=list[StorageProfileRead])
def list_storage_profiles(
    skip: int = 0,
    limit: int = 100,
    character_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return storage_profiles_service.get_multi(
        db, skip=skip, limit=limit, character_id=character_id, user_id=current_user.id
    )


@router.post("", response_model=StorageProfileRead, status_code=status.HTTP_201_CREATED)
def create_storage_profile(
    payload: StorageProfileCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    character = characters_service.get(db, payload.character_id, current_user.id)
    if not character:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")

    existing = storage_profiles_service.get_by_character_id(db, payload.character_id)
    if existing:
        raise HTTPException(status_code=409, detail="Esse personagem já possui um perfil de baú")

    return storage_profiles_service.create(db, payload.model_dump())


@router.get("/{profile_id}", response_model=StorageProfileRead)
def get_storage_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = storage_profiles_service.get(db, profile_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Perfil de baú não encontrado")
    return item


@router.put("/{profile_id}", response_model=StorageProfileRead)
def update_storage_profile(
    profile_id: int,
    payload: StorageProfileUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    profile = storage_profiles_service.get_model(db, profile_id, current_user.id)
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil de baú não encontrado")

    next_character_id = payload.character_id if payload.character_id is not None else profile.character_id
    character = characters_service.get(db, next_character_id, current_user.id)
    if not character:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")

    existing = storage_profiles_service.get_by_character_id(db, next_character_id, exclude_id=profile_id)
    if existing:
        raise HTTPException(status_code=409, detail="Esse personagem já possui um perfil de baú")

    return storage_profiles_service.update(db, profile, payload.model_dump(exclude_unset=True))


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_storage_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = storage_profiles_service.remove(db, profile_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Perfil de baú não encontrado")
    return None
