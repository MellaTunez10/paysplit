from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.notification import Notification


def create_notification(
    user_id: UUID,
    title: str,
    message: str,
    db: Session,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
    )
    db.add(notification)
    return notification


def get_user_notifications(
    user_id: UUID,
    db: Session,
    limit: int = 20,
    offset: int = 0,
) -> list[Notification]:
    statement = (
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(statement).all())


def mark_notification_as_read(
    notification_id: UUID,
    user_id: UUID,
    db: Session,
) -> Notification:
    notification = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
        )
    )

    if notification is None:
        raise ValueError("Notification not found")

    notification.is_read = True
    db.commit()
    db.refresh(notification)
    return notification
