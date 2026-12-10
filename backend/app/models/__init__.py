"""SQLAlchemy models registered with the shared declarative base."""

from app.models.auth_refresh_token import AuthRefreshToken
from app.models.booking import Booking
from app.models.check_in import CheckIn
from app.models.class_session import ClassSession
from app.models.class_type import ClassType
from app.models.coaching_group import CoachingGroup, GroupFormat, GroupMembership
from app.models.enums import (
    BookingStatus,
    CheckInMethod,
    MembershipStatus,
    PaymentMethod,
    PaymentStatus,
    UserRole,
)
from app.models.group_invite import GroupInvite
from app.models.group_message import GroupMessage
from app.models.membership import Membership
from app.models.membership_type import MembershipType
from app.models.payment import Payment
from app.models.planned_workout import PlannedWorkout
from app.models.program_assignment import ProgramAssignment
from app.models.program_occurrence import ProgramOccurrence
from app.models.user import User
from app.models.workout_program import WorkoutProgram, WorkoutProgramItem

__all__ = [
    "AuthRefreshToken",
    "Booking",
    "BookingStatus",
    "CheckIn",
    "CheckInMethod",
    "ClassSession",
    "ClassType",
    "CoachingGroup",
    "GroupFormat",
    "GroupMembership",
    "GroupMessage",
    "GroupInvite",
    "Membership",
    "MembershipStatus",
    "MembershipType",
    "Payment",
    "PaymentMethod",
    "PaymentStatus",
    "PlannedWorkout",
    "ProgramAssignment",
    "ProgramOccurrence",
    "User",
    "UserRole",
    "WorkoutProgram",
    "WorkoutProgramItem",
]
