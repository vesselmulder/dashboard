from datetime import datetime, timedelta, timezone
from sqlalchemy import and_, desc
from sqlalchemy.orm import Session

from app.models.character import Character
from app.models.character_status_transition import CharacterStatusTransition


class CharacterStatusTransitionService:
    """Serviço para consultar e gerenciar histórico de transições de status de personagens."""

    def get_transitions(self, db: Session, character_id: int, limit: int = 100, days: int = 7) -> list[dict]:
        """Retorna transições de status recentes de um personagem.
        
        Args:
            character_id: ID do personagem
            limit: Máximo de registros a retornar
            days: Apenas transições dos últimos N dias
        
        Returns:
            Lista de transições ordenada por data decrescente
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
        
        transitions = (
            db.query(CharacterStatusTransition)
            .filter(
                and_(
                    CharacterStatusTransition.character_id == character_id,
                    CharacterStatusTransition.created_at >= cutoff_date
                )
            )
            .order_by(desc(CharacterStatusTransition.created_at))
            .limit(limit)
            .all()
        )
        
        return [
            {
                "id": t.id,
                "character_id": t.character_id,
                "previous_status": t.previous_status,
                "new_status": t.new_status,
                "was_online": bool(t.was_online) if t.was_online is not None else None,
                "is_online": bool(t.is_online) if t.is_online is not None else None,
                "offline_count_before": t.offline_count_before,
                "offline_count_after": t.offline_count_after,
                "reason": t.reason,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in transitions
        ]

    def get_recent_relog_events(self, db: Session, character_id: int, hours: int = 1) -> list[dict]:
        """Retorna eventos recentes de relog (mudança de online para offline/online nos últimas N horas).
        
        Útil para detectar accounts que reloga muito rápido.
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(hours=hours)
        
        transitions = (
            db.query(CharacterStatusTransition)
            .filter(
                and_(
                    CharacterStatusTransition.character_id == character_id,
                    CharacterStatusTransition.created_at >= cutoff_date,
                    CharacterStatusTransition.reason == "online_status_change"
                )
            )
            .order_by(desc(CharacterStatusTransition.created_at))
            .all()
        )
        
        return [
            {
                "timestamp": t.created_at.isoformat() if t.created_at else None,
                "was_online": bool(t.was_online) if t.was_online is not None else None,
                "is_online": bool(t.is_online) if t.is_online is not None else None,
            }
            for t in transitions
        ]

    def get_offline_count_history(self, db: Session, character_id: int, limit: int = 50) -> list[dict]:
        """Retorna histórico de mudanças no contador offline.
        
        Mostra quando o personagem ficou offline (offline_count aumentou).
        """
        transitions = (
            db.query(CharacterStatusTransition)
            .filter(
                and_(
                    CharacterStatusTransition.character_id == character_id,
                    CharacterStatusTransition.reason == "offline_count_increase"
                )
            )
            .order_by(desc(CharacterStatusTransition.created_at))
            .limit(limit)
            .all()
        )
        
        return [
            {
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "offline_count_before": t.offline_count_before,
                "offline_count_after": t.offline_count_after,
                "increase": (t.offline_count_after or 0) - (t.offline_count_before or 0),
            }
            for t in transitions
        ]

    def get_character_status(self, db: Session, character_id: int) -> dict | None:
        """Retorna o status atual e última transição de um personagem."""
        character = db.query(Character).filter(Character.id == character_id).first()
        if not character:
            return None
        
        last_transition = (
            db.query(CharacterStatusTransition)
            .filter(CharacterStatusTransition.character_id == character_id)
            .order_by(desc(CharacterStatusTransition.created_at))
            .first()
        )
        
        return {
            "character_id": character.id,
            "nome": character.nome,
            "status_geral": character.status_geral,
            "last_transition": {
                "created_at": last_transition.created_at.isoformat() if last_transition else None,
                "previous_status": last_transition.previous_status if last_transition else None,
                "new_status": last_transition.new_status if last_transition else None,
                "was_online": bool(last_transition.was_online) if last_transition and last_transition.was_online is not None else None,
                "is_online": bool(last_transition.is_online) if last_transition and last_transition.is_online is not None else None,
                "reason": last_transition.reason if last_transition else None,
            } if last_transition else None,
        }


character_status_transition_service = CharacterStatusTransitionService()
