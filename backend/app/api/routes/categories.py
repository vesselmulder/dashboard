from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.category import CategoryCreate, CategoryRead, CategoryUpdate
from app.services.categories_service import categories_service

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryRead])
def list_categories(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return categories_service.get_multi(db, user_id=current_user.id, skip=skip, limit=limit)


@router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    existing = categories_service.get_by_name(db, payload.nome, current_user.id)
    if existing:
        raise HTTPException(status_code=409, detail="Categoria já cadastrada")
    return categories_service.create(db, payload.model_dump(), current_user.id)


@router.get("/{category_id}", response_model=CategoryRead)
def get_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = categories_service.get(db, category_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    return item


@router.put("/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int,
    payload: CategoryUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    item = categories_service.get(db, category_id, current_user.id)
    if not item:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    if payload.nome and payload.nome != item.nome:
        existing = categories_service.get_by_name(db, payload.nome, current_user.id)
        if existing:
            raise HTTPException(status_code=409, detail="Categoria já cadastrada")
    return categories_service.update(db, item, payload.model_dump(exclude_unset=True))


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = categories_service.remove(db, category_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    return None
