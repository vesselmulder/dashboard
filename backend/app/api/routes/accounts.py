from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.account import AccountCreate, AccountRead, AccountUpdate
from app.services.accounts_service import accounts_service
from app.services.dashboard_service import dashboard_service

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountRead])
def list_accounts(
    skip: int = 0,
    limit: int = 1000,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return accounts_service.get_multi(db, user_id=current_user.id, skip=skip, limit=limit)


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    existing = accounts_service.get_by_login(db, payload.login, current_user.id)
    if existing:
        raise HTTPException(status_code=409, detail="Ja existe uma conta com esse login")
    result = accounts_service.create(db, payload.model_dump(), current_user.id)
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.get("/{account_id}", response_model=AccountRead)
def get_account(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    return account


@router.put("/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int,
    payload: AccountUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    if payload.login and payload.login != account.login:
        existing = accounts_service.get_by_login(db, payload.login, current_user.id)
        if existing:
            raise HTTPException(status_code=409, detail="Ja existe uma conta com esse login")
    result = accounts_service.update(db, account, payload.model_dump(exclude_unset=True))
    dashboard_service.invalidate_live_cache(current_user.id)
    return result


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    removed = accounts_service.remove(db, account_id, current_user.id)
    if not removed:
        raise HTTPException(status_code=404, detail="Conta não encontrada")
    dashboard_service.invalidate_live_cache(current_user.id)
    return None
