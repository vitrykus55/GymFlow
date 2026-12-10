from datetime import datetime

from sqlalchemy import ColumnElement, SQLColumnExpression, and_, or_, select

from app.models.coaching_group import GroupMembership
from app.models.planned_workout import PlannedWorkout
from app.models.program_assignment import ProgramAssignment


def group_workout_visible(
    group_id: int | SQLColumnExpression[int | None], user_id: int, now: datetime
) -> ColumnElement[bool]:
    """Match current membership or a historical interval overlapping a completed workout."""
    return (
        select(GroupMembership.id)
        .where(
            GroupMembership.group_id == group_id,
            GroupMembership.user_id == user_id,
            GroupMembership.joined_at <= now,
            GroupMembership.joined_at < PlannedWorkout.ends_at,
            or_(
                GroupMembership.left_at.is_(None),
                and_(
                    GroupMembership.left_at > GroupMembership.joined_at,
                    PlannedWorkout.starts_at < GroupMembership.left_at,
                    PlannedWorkout.ends_at <= now,
                ),
            ),
        )
        .correlate(PlannedWorkout, ProgramAssignment)
        .exists()
    )
