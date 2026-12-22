"""Atomic EXP ledger, timezone-aware streak tracking, protection, and milestone awards."""

from datetime import date, datetime, timedelta, timezone, tzinfo
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.learning import (
    DailyLearningTask,
    ExpTransaction,
    LearningDailyActivity,
    UserBadge,
    UserLearningProfile,
)

logger = logging.getLogger(__name__)

# Standard-library fixed-offset fallback for environments lacking system tzdata (e.g. minimal Windows)
_FALLBACK_OFFSETS: Dict[str, timezone] = {
    "utc": timezone.utc,
    "etc/utc": timezone.utc,
    "asia/kolkata": timezone(timedelta(hours=5, minutes=30)),
    "asia/calcutta": timezone(timedelta(hours=5, minutes=30)),
    "america/new_york": timezone(timedelta(hours=-5)),
    "america/los_angeles": timezone(timedelta(hours=-8)),
    "europe/london": timezone.utc,
}


def resolve_timezone(tz_name: Optional[str]) -> tzinfo:
    """Resolve an IANA timezone name or +/-HH:MM offset without external packages."""
    candidate = (tz_name or "").strip() or getattr(settings, "LEARNING_DEFAULT_TIMEZONE", "Asia/Kolkata")
    try:
        return ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        pass

    lower = candidate.lower()
    if lower in _FALLBACK_OFFSETS:
        return _FALLBACK_OFFSETS[lower]

    offset_match = re.match(r"^([+-])(\d{2}):(\d{2})$", candidate)
    if offset_match:
        sign = 1 if offset_match.group(1) == "+" else -1
        hours = int(offset_match.group(2))
        minutes = int(offset_match.group(3))
        if hours <= 14 and minutes < 60:
            return timezone(sign * timedelta(hours=hours, minutes=minutes))

    raise ValueError(f"Unsupported timezone identifier: '{candidate}'")


def compute_study_local_date(
    now_utc: Optional[datetime] = None,
    user_timezone: Optional[str] = None,
    cutoff_hour: Optional[int] = None,
) -> date:
    """Map UTC timestamp to the user's study date honoring late-night grace cutoff."""
    utc_dt = now_utc or datetime.now(timezone.utc)
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    else:
        utc_dt = utc_dt.astimezone(timezone.utc)

    try:
        tz = resolve_timezone(user_timezone)
    except ValueError:
        tz = resolve_timezone(getattr(settings, "LEARNING_DEFAULT_TIMEZONE", "Asia/Kolkata"))

    local_dt = utc_dt.astimezone(tz)
    grace_hour = (
        cutoff_hour
        if cutoff_hour is not None
        else getattr(settings, "STREAK_DAY_CUTOFF_HOUR", 3)
    )
    if local_dt.hour < grace_hour:
        return local_dt.date() - timedelta(days=1)
    return local_dt.date()


class GamificationService:
    """Manages EXP transactions, streaks, streak protection, and milestone badges."""

    def __init__(self, db: Session):
        self.db = db

    def _get_or_create_profile_locked(self, user_id: UUID) -> UserLearningProfile:
        """Fetch UserLearningProfile with row-level lock (SELECT ... FOR UPDATE)."""
        profile = (
            self.db.query(UserLearningProfile)
            .filter(UserLearningProfile.user_id == user_id)
            .with_for_update()
            .first()
        )
        if profile is not None:
            return profile

        default_tz = getattr(settings, "LEARNING_DEFAULT_TIMEZONE", "Asia/Kolkata")
        try:
            with self.db.begin_nested():
                profile = UserLearningProfile(
                    user_id=user_id,
                    exp_balance=0,
                    current_streak=0,
                    longest_streak=0,
                    streak_cycle_id=1,
                    user_timezone=default_tz,
                    auto_streak_protection=True,
                )
                self.db.add(profile)
                self.db.flush()
            return profile
        except IntegrityError:
            profile = (
                self.db.query(UserLearningProfile)
                .filter(UserLearningProfile.user_id == user_id)
                .with_for_update()
                .first()
            )
            if profile is None:
                raise
            return profile

    def _append_exp_transaction(
        self,
        profile: UserLearningProfile,
        delta_exp: int,
        tx_type: str,
        reference_id: Optional[str],
        idempotency_key: str,
        description: str,
    ) -> Tuple[ExpTransaction, bool]:
        """Insert one append-only ledger entry and update balance atomically."""
        existing = (
            self.db.query(ExpTransaction)
            .filter(ExpTransaction.idempotency_key == idempotency_key)
            .first()
        )
        if existing is not None:
            return existing, False

        new_balance = (profile.exp_balance or 0) + delta_exp
        if new_balance < 0:
            raise ValueError(
                f"Insufficient EXP balance: have {profile.exp_balance}, need {abs(delta_exp)}"
            )

        profile.exp_balance = new_balance
        tx = ExpTransaction(
            user_id=profile.user_id,
            delta_exp=delta_exp,
            balance_after=new_balance,
            tx_type=tx_type,
            reference_id=reference_id,
            idempotency_key=idempotency_key,
            description=description,
        )
        self.db.add(tx)
        self.db.flush()
        return tx, True

    def _apply_rollover_on_locked_profile(
        self,
        profile: UserLearningProfile,
        study_date: date,
    ) -> Tuple[Optional[str], bool]:
        """Protect a 1-day gap with EXP when eligible or reset broken streaks cleanly."""
        last_date = profile.last_activity_local_date
        if last_date is None or (profile.current_streak or 0) == 0:
            return None, False

        delta_days = (study_date - last_date).days
        if delta_days <= 1:
            return None, False

        protection_cost = getattr(settings, "STREAK_PROTECTION_COST_EXP", 50)
        max_consecutive_protected = getattr(settings, "STREAK_MAX_CONSECUTIVE_PROTECTED_DAYS", 1)

        if delta_days == 2 and profile.auto_streak_protection and (profile.exp_balance or 0) >= protection_cost:
            missed_date = study_date - timedelta(days=1)

            # Check consecutive protected-day cap so protection cannot chain indefinitely
            prior_days = (
                self.db.query(LearningDailyActivity)
                .filter(
                    LearningDailyActivity.user_id == profile.user_id,
                    LearningDailyActivity.activity_local_date <= last_date,
                    LearningDailyActivity.streak_cycle_id == profile.streak_cycle_id,
                )
                .order_by(LearningDailyActivity.activity_local_date.desc())
                .limit(max_consecutive_protected)
                .all()
            )
            consecutive_protected = 0
            for act in prior_days:
                if act.activity_type == "PROTECTED":
                    consecutive_protected += 1
                else:
                    break

            already_missed_row = (
                self.db.query(LearningDailyActivity)
                .filter(
                    and_(
                        LearningDailyActivity.user_id == profile.user_id,
                        LearningDailyActivity.activity_local_date == missed_date,
                    )
                )
                .first()
            )

            if consecutive_protected < max_consecutive_protected and already_missed_row is None:
                idem_key = f"protect:{profile.user_id}:{missed_date.isoformat()}"
                _, applied = self._append_exp_transaction(
                    profile=profile,
                    delta_exp=-protection_cost,
                    tx_type="STREAK_PROTECTION_SPEND",
                    reference_id=missed_date.isoformat(),
                    idempotency_key=idem_key,
                    description=f"Protected streak on missed day {missed_date.isoformat()}",
                )
                if applied:
                    protected_row = LearningDailyActivity(
                        user_id=profile.user_id,
                        activity_local_date=missed_date,
                        activity_type="PROTECTED",
                        streak_cycle_id=profile.streak_cycle_id,
                        streak_day_number=profile.current_streak,
                        task_id=None,
                        exp_delta=-protection_cost,
                    )
                    self.db.add(protected_row)
                    profile.last_activity_local_date = missed_date
                    self.db.flush()

                notice = (
                    f"{protection_cost} EXP used to protect your {profile.current_streak}-day streak "
                    f"for {missed_date.isoformat()}. Your queued task remains next."
                )
                return notice, True

        # Gap too large or insufficient EXP -> reset active streak cleanly (never negative)
        prev_streak = profile.current_streak
        missed_date = last_date + timedelta(days=1)
        protected_prev = locals().get("consecutive_protected", 0)
        if delta_days == 2 and protected_prev == 0:
            profile.recoverable_streak = prev_streak
            profile.recoverable_missed_date = missed_date
        else:
            profile.recoverable_streak = 0
            profile.recoverable_missed_date = None
        profile.current_streak = 0
        profile.streak_cycle_id = (profile.streak_cycle_id or 1) + 1
        self.db.flush()
        notice = (
            f"Your {prev_streak}-day streak reset after missing more than 1 study day or having insufficient EXP."
            if delta_days > 2 or (profile.exp_balance or 0) < protection_cost
            else f"Your {prev_streak}-day streak reset after reaching the consecutive streak-protection limit."
        )
        return notice, False

    def refill_broken_streak(
        self,
        user_id: UUID,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Spend EXP to restore a recently broken 1-day streak while keeping queued tasks."""
        profile = self._get_or_create_profile_locked(user_id)
        recoverable = int(profile.recoverable_streak or 0)
        missed_date = profile.recoverable_missed_date
        if recoverable <= 0 or missed_date is None:
            raise ValueError("No broken streak available to refill.")

        study_date = compute_study_local_date(now_utc, profile.user_timezone)
        if (study_date - missed_date).days > 2:
            raise ValueError("Broken streak recovery window has expired.")

        cost = getattr(settings, "STREAK_PROTECTION_COST_EXP", 50)
        if (profile.exp_balance or 0) < cost:
            raise ValueError(f"Need {cost} EXP to refill streak, but current balance is {profile.exp_balance}.")

        existing_row = (
            self.db.query(LearningDailyActivity)
            .filter(
                and_(
                    LearningDailyActivity.user_id == user_id,
                    LearningDailyActivity.activity_local_date == missed_date,
                )
            )
            .first()
        )
        if existing_row is not None:
            raise ValueError("Missed day already recorded.")

        idem_key = f"refill:{user_id}:{missed_date.isoformat()}"
        self._append_exp_transaction(
            profile=profile,
            delta_exp=-cost,
            tx_type="STREAK_PROTECTION_SPEND",
            reference_id=missed_date.isoformat(),
            idempotency_key=idem_key,
            description=f"Refilled broken {recoverable}-day streak for {missed_date.isoformat()}",
        )

        # Preserve any same-day completion already achieved today cleanly on top of restored streak
        acted_today_row = (
            self.db.query(LearningDailyActivity)
            .filter(
                and_(
                    LearningDailyActivity.user_id == user_id,
                    LearningDailyActivity.activity_local_date == study_date,
                    LearningDailyActivity.activity_type == "COMPLETED",
                )
            )
            .first()
        )
        restored_cycle_id = max(1, (profile.streak_cycle_id or 1) - 1)
        protected_row = LearningDailyActivity(
            user_id=user_id,
            activity_local_date=missed_date,
            activity_type="PROTECTED",
            streak_cycle_id=restored_cycle_id,
            streak_day_number=recoverable,
            task_id=None,
            exp_delta=-cost,
        )
        self.db.add(protected_row)

        if acted_today_row is not None:
            profile.current_streak = recoverable + 1
            acted_today_row.streak_cycle_id = restored_cycle_id
            acted_today_row.streak_day_number = profile.current_streak
        else:
            profile.current_streak = recoverable
            profile.last_activity_local_date = missed_date

        profile.streak_cycle_id = restored_cycle_id
        if profile.current_streak > (profile.longest_streak or 0):
            profile.longest_streak = profile.current_streak
        profile.recoverable_streak = 0
        profile.recoverable_missed_date = None
        self.db.flush()

        notice = (
            f"Refilled {recoverable}-day streak using {cost} EXP for {missed_date.isoformat()}."
        )
        return {
            "profile": profile,
            "exp_spent": cost,
            "restored_streak": profile.current_streak,
            "notice": notice,
        }

    def sync_streak_state(
        self,
        user_id: UUID,
        now_utc: Optional[datetime] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Synchronize missed-day streak protection or reset when returning on GET /today."""
        profile = self._get_or_create_profile_locked(user_id)
        study_date = compute_study_local_date(now_utc, profile.user_timezone)
        notice, protected = self._apply_rollover_on_locked_profile(profile, study_date)

        completed_today = (
            self.db.query(LearningDailyActivity)
            .filter(
                and_(
                    LearningDailyActivity.user_id == user_id,
                    LearningDailyActivity.activity_local_date == study_date,
                    LearningDailyActivity.activity_type == "COMPLETED",
                )
            )
            .first()
            is not None
        )

        # Fallback: show recent protection notice from today's missed-day protected row if just protected earlier today
        if notice is None and (profile.last_activity_local_date == study_date - timedelta(days=1)):
            yesterday_act = (
                self.db.query(LearningDailyActivity)
                .filter(
                    and_(
                        LearningDailyActivity.user_id == user_id,
                        LearningDailyActivity.activity_local_date == study_date - timedelta(days=1),
                        LearningDailyActivity.activity_type == "PROTECTED",
                    )
                )
                .first()
            )
            if yesterday_act is not None:
                notice = (
                    f"{abs(yesterday_act.exp_delta)} EXP used to protect your "
                    f"{yesterday_act.streak_day_number}-day streak for {yesterday_act.activity_local_date.isoformat()}."
                )

        if commit:
            self.db.commit()
            self.db.refresh(profile)

        return {
            "profile": profile,
            "study_date": study_date,
            "completed_today": completed_today,
            "protection_notice": notice,
            "streak_protected": protected,
        }

    def record_task_completion(
        self,
        user_id: UUID,
        task: DailyLearningTask,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Credit task EXP, update daily streak, and unlock milestones inside caller transaction."""
        profile = self._get_or_create_profile_locked(user_id)
        study_date = compute_study_local_date(now_utc, profile.user_timezone)
        protection_notice, _ = self._apply_rollover_on_locked_profile(profile, study_date)

        task.completed_local_date = study_date

        base_exp = getattr(settings, "EXP_TASK_BASE", 25)
        tx, credited_base = self._append_exp_transaction(
            profile=profile,
            delta_exp=base_exp,
            tx_type="TASK_COMPLETION",
            reference_id=str(task.id),
            idempotency_key=f"task_complete:{user_id}:{task.id}",
            description=f"Completed learning task: {task.title}",
        )
        total_exp_awarded = tx.delta_exp if credited_base else 0

        existing_today = (
            self.db.query(LearningDailyActivity)
            .filter(
                and_(
                    LearningDailyActivity.user_id == user_id,
                    LearningDailyActivity.activity_local_date == study_date,
                )
            )
            .first()
        )
        if existing_today is None:
            profile.current_streak = (profile.current_streak or 0) + 1
            if profile.current_streak > (profile.longest_streak or 0):
                profile.longest_streak = profile.current_streak
            profile.last_activity_local_date = study_date

            daily_row = LearningDailyActivity(
                user_id=user_id,
                activity_local_date=study_date,
                activity_type="COMPLETED",
                streak_cycle_id=profile.streak_cycle_id,
                streak_day_number=profile.current_streak,
                task_id=task.id,
                exp_delta=base_exp if credited_base else 0,
            )
            self.db.add(daily_row)
            self.db.flush()

        unlocked_badges: List[UserBadge] = []
        milestones = getattr(settings, "STREAK_MILESTONE_REWARDS", {})
        once_lifetime = getattr(settings, "MILESTONE_BONUS_ONCE_PER_USER", True)

        if profile.current_streak in milestones:
            bonus_exp, badge_code, badge_name = milestones[profile.current_streak]
            context_key = "lifetime" if once_lifetime else f"cycle:{profile.streak_cycle_id}"
            existing_badge = (
                self.db.query(UserBadge)
                .filter(
                    and_(
                        UserBadge.user_id == user_id,
                        UserBadge.badge_code == badge_code,
                        UserBadge.context_key == context_key,
                    )
                )
                .first()
            )
            if existing_badge is None:
                badge = UserBadge(
                    user_id=user_id,
                    badge_code=badge_code,
                    badge_name=badge_name,
                    category="STREAK_MILESTONE",
                    context_key=context_key,
                    metadata_json={
                        "streak_days": profile.current_streak,
                        "bonus_exp": bonus_exp,
                        "streak_cycle_id": profile.streak_cycle_id,
                    },
                )
                self.db.add(badge)
                self.db.flush()

                _, bonus_credited = self._append_exp_transaction(
                    profile=profile,
                    delta_exp=bonus_exp,
                    tx_type="STREAK_MILESTONE",
                    reference_id=str(badge.id),
                    idempotency_key=f"milestone:{user_id}:{badge_code}:{context_key}",
                    description=f"Reached {profile.current_streak}-day streak ({badge_name})",
                )
                if bonus_credited:
                    total_exp_awarded += bonus_exp
                unlocked_badges.append(badge)

        return {
            "exp_awarded": total_exp_awarded,
            "exp_balance": profile.exp_balance,
            "current_streak": profile.current_streak,
            "longest_streak": profile.longest_streak,
            "study_date": study_date,
            "protection_notice": protection_notice,
            "unlocked_badges": unlocked_badges,
        }

    def credit_custom_badge(
        self,
        user_id: UUID,
        badge_code: str,
        badge_name: str,
        category: str,
        context_key: str,
        bonus_exp: int,
        metadata_json: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[UserBadge], bool, int]:
        """Award an idempotent non-streak badge (e.g. Weakness Conqueror) + optional EXP."""
        profile = self._get_or_create_profile_locked(user_id)
        existing = (
            self.db.query(UserBadge)
            .filter(
                and_(
                    UserBadge.user_id == user_id,
                    UserBadge.badge_code == badge_code,
                    UserBadge.context_key == context_key,
                )
            )
            .first()
        )
        if existing is not None:
            return existing, False, 0

        badge = UserBadge(
            user_id=user_id,
            badge_code=badge_code,
            badge_name=badge_name,
            category=category,
            context_key=context_key,
            metadata_json=metadata_json or {},
        )
        self.db.add(badge)
        self.db.flush()

        awarded_exp = 0
        if bonus_exp > 0:
            _, credited = self._append_exp_transaction(
                profile=profile,
                delta_exp=bonus_exp,
                tx_type="IMPROVEMENT_BADGE",
                reference_id=str(badge.id),
                idempotency_key=f"badge:{user_id}:{badge_code}:{context_key}",
                description=f"Unlocked {badge_name}",
            )
            if credited:
                awarded_exp = bonus_exp

        return badge, True, awarded_exp


def get_gamification_service(db: Session) -> GamificationService:
    """Factory returning a GamificationService bound to a database session."""
    return GamificationService(db)
