"""Circular LRU learning plan builder and hybrid post-interview updater."""

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.learning import DailyLearningTask, UserLearningProfile, UserWeakness
from app.models.skill import Skill, UserSkillLevel
from app.services.learning.task_generator import (
    build_learning_task_payload,
    get_eligible_families_for_skill,
    pick_next_task_family,
)
from app.services.rag.embedding_service import embedding_service

logger = logging.getLogger(__name__)


class PlanService:
    """Builds interleaved sequential daily tasks with hybrid refresh after interviews."""

    def __init__(self, db: Session):
        self.db = db

    def build_or_refresh_plan(
        self,
        user_id: UUID,
        steps_per_weakness: Optional[int] = None,
        max_queue_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Refresh the pending task queue without disrupting completed or active tasks."""
        resolved_steps = (
            steps_per_weakness
            if steps_per_weakness is not None
            else getattr(settings, "LEARNING_DEFAULT_STEPS_PER_WEAKNESS", 3)
        )
        resolved_max_queue: Optional[int] = max_queue_size
        now_epoch = datetime.min.replace(tzinfo=timezone.utc)
        open_weaknesses = (
            self.db.query(UserWeakness, Skill)
            .join(Skill, UserWeakness.skill_id == Skill.id)
            .filter(
                UserWeakness.user_id == user_id,
                UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
            )
            .all()
        )
        open_weakness_ids = {wk.id for wk, _ in open_weaknesses}

        # 1. Keep COMPLETED, ACTIVE, and already-assigned tasks permanently untouched.
        # Only cancel unallocated (assigned_day IS NULL) PENDING tasks whose weakness is resolved.
        existing_queue = (
            self.db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            )
            .order_by(DailyLearningTask.assigned_day.asc().nullslast(), DailyLearningTask.queue_position.asc())
            .all()
        )
        cancelled_count = 0
        surviving_queue: List[DailyLearningTask] = []
        active_task: Optional[DailyLearningTask] = None

        for task in existing_queue:
            if task.status == "ACTIVE" or task.assigned_day is not None:
                if task.status == "ACTIVE":
                    active_task = task
                surviving_queue.append(task)
                continue
            if task.weakness_id is not None and task.weakness_id not in open_weakness_ids:
                task.status = "CANCELLED"
                cancelled_count += 1
            else:
                surviving_queue.append(task)

        # Count how many non-completed tasks are already queued per weakness
        queued_per_weakness: Dict[UUID, int] = defaultdict(int)
        for task in surviving_queue:
            if task.weakness_id is not None:
                queued_per_weakness[task.weakness_id] += 1

        # 2. Load recent task history (30 completed lookback + all surviving) for hard/semantic anti-repeat
        lookback_limit = getattr(settings, "LEARNING_DEDUPE_LOOKBACK_TASKS", 30)
        recent_completed = (
            self.db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.status == "COMPLETED",
            )
            .order_by(DailyLearningTask.completed_at.desc().nullslast())
            .limit(lookback_limit)
            .all()
        )

        existing_hashes: Set[str] = set()
        excluded_source_qids: Set[UUID] = set()
        past_by_skill: Dict[int, List[DailyLearningTask]] = defaultdict(list)
        last_family_by_skill: Dict[int, str] = {}
        family_counts_by_skill: Dict[int, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        max_step_by_weakness: Dict[UUID, int] = defaultdict(int)

        # Process surviving tasks from earliest to latest so the last appended task sets last_family_by_skill
        for task in recent_completed:
            existing_hashes.add(task.normalized_hash)
            if task.source_question_id:
                excluded_source_qids.add(task.source_question_id)
            past_by_skill[task.skill_id].append(task)
            last_family_by_skill.setdefault(task.skill_id, task.task_family)
            family_counts_by_skill[task.skill_id][task.task_family] += 1
            if task.weakness_id and task.step_index > max_step_by_weakness[task.weakness_id]:
                max_step_by_weakness[task.weakness_id] = task.step_index

        for task in surviving_queue:
            existing_hashes.add(task.normalized_hash)
            if task.source_question_id:
                excluded_source_qids.add(task.source_question_id)
            past_by_skill[task.skill_id].insert(0, task)
            last_family_by_skill[task.skill_id] = task.task_family
            family_counts_by_skill[task.skill_id][task.task_family] += 1
            if task.weakness_id and task.step_index > max_step_by_weakness[task.weakness_id]:
                max_step_by_weakness[task.weakness_id] = task.step_index

        # 3. Circular LRU interleaving: prioritize unqueued weaknesses first, then priority bucket, oldest practiced, tier
        ordered_weaknesses = sorted(
            open_weaknesses,
            key=lambda pair: (
                0 if queued_per_weakness[pair[0].id] == 0 else 1,
                -int(pair[0].priority_score // 15),
                pair[0].last_practiced_at or now_epoch,
                pair[1].tier or 1,
                pair[1].canonical_name,
                str(pair[0].id),
            ),
        )

        # Preload per-skill levels to calibrate task difficulty (never above MAX_QUESTION_LEVEL)
        skill_levels_rows = (
            self.db.query(UserSkillLevel)
            .filter(UserSkillLevel.user_id == user_id)
            .all()
        )
        level_by_skill = {row.skill_id: row.level for row in skill_levels_rows}
        default_level = getattr(settings, "DEFAULT_USER_LEVEL", 2)
        max_level = getattr(settings, "MAX_QUESTION_LEVEL", 4)

        # Ensure brand-new/unqueued open weaknesses can enter a full PENDING queue by trimming tail steps
        unqueued_weaknesses = [
            (wk, sk) for wk, sk in ordered_weaknesses if queued_per_weakness[wk.id] == 0
        ]
        if (
            resolved_max_queue is not None
            and unqueued_weaknesses
            and len(surviving_queue) + len(unqueued_weaknesses) > resolved_max_queue
        ):
            slots_needed = (len(surviving_queue) + len(unqueued_weaknesses)) - resolved_max_queue
            # Evict lowest-priority / highest-step PENDING tasks from tail, preserving ACTIVE tasks
            evict_candidates = sorted(
                [t for t in surviving_queue if t.status == "PENDING"],
                key=lambda t: (-(t.step_index or 1), -(t.queue_position or 0)),
            )
            evicted_ids: Set[UUID] = set()
            for cand in evict_candidates[:slots_needed]:
                cand.status = "CANCELLED"
                cancelled_count += 1
                evicted_ids.add(cand.id)
                if cand.weakness_id is not None:
                    queued_per_weakness[cand.weakness_id] = max(0, queued_per_weakness[cand.weakness_id] - 1)
            surviving_queue = [t for t in surviving_queue if t.id not in evicted_ids]

        # Build new tasks round-robin (1 step per weakness per round) until quota or max_queue_size
        newly_created: List[DailyLearningTask] = []
        active_high_priority_inserts: List[DailyLearningTask] = []
        unqueued_weakness_ids = {wk.id for wk, _ in unqueued_weaknesses}

        for round_idx in range(1, resolved_steps + 1):
            for weakness, skill in ordered_weaknesses:
                if (
                    resolved_max_queue is not None
                    and len(surviving_queue) + len(newly_created) >= resolved_max_queue
                ):
                    break
                if queued_per_weakness[weakness.id] >= resolved_steps:
                    continue

                step_index = max_step_by_weakness[weakness.id] + 1
                max_step_by_weakness[weakness.id] = step_index
                queued_per_weakness[weakness.id] += 1

                eligible_families = get_eligible_families_for_skill(skill)
                last_fam = last_family_by_skill.get(skill.id)
                chosen_family = pick_next_task_family(
                    eligible_families=eligible_families,
                    step_index=step_index,
                    last_family_for_skill=last_fam,
                    family_counts_for_skill=family_counts_by_skill[skill.id],
                )

                target_diff = max(
                    1,
                    min(max_level, level_by_skill.get(skill.id, weakness.baseline_difficulty or default_level)),
                )
                payload = build_learning_task_payload(
                    db=self.db,
                    weakness=weakness,
                    skill=skill,
                    step_index=step_index,
                    task_family=chosen_family,
                    target_difficulty=target_diff,
                    past_skill_tasks=past_by_skill[skill.id],
                    existing_hashes=existing_hashes,
                    excluded_source_qids=excluded_source_qids,
                )
                if payload is None:
                    logger.warning(
                        f"Could not build valid micro-task for weakness {weakness.id} (skill={skill.canonical_name})"
                    )
                    if queued_per_weakness[weakness.id] <= 1:
                        weakness.generation_status = "FAILED"
                    continue

                weakness.generation_status = "GENERATED"

                new_task = DailyLearningTask(
                    user_id=user_id,
                    weakness_id=weakness.id,
                    skill_id=skill.id,
                    queue_position=9999,
                    assigned_day=None,
                    step_index=step_index,
                    task_family=chosen_family,
                    task_type="mcq_micro_lesson",
                    subtopic_key=weakness.subtopic_key,
                    difficulty=target_diff,
                    source=payload["source"],
                    source_question_id=payload["source_question_id"],
                    slot_status="READY",
                    content_status="PENDING",
                    version=1,
                    title=payload["title"],
                    teaching_paragraph_1=payload.get("teaching_paragraph_1", ""),
                    teaching_paragraph_2=payload.get("teaching_paragraph_2", ""),
                    mcq_questions=payload.get("mcq_questions", []),
                    expected_key_points=payload["expected_key_points"],
                    normalized_hash=payload["normalized_hash"],
                    embedding=payload["embedding"],
                    embedding_model=payload["embedding_model"],
                    status="PENDING",
                )
                self.db.add(new_task)

                existing_hashes.add(payload["normalized_hash"])
                if payload["source_question_id"]:
                    excluded_source_qids.add(payload["source_question_id"])
                past_by_skill[skill.id].insert(0, new_task)
                last_family_by_skill[skill.id] = chosen_family
                family_counts_by_skill[skill.id][chosen_family] += 1
                newly_created.append(new_task)

                # Prioritize newly discovered or high-severity round-1 weaknesses right behind ACTIVE head
                if (
                    round_idx == 1
                    and surviving_queue
                    and (weakness.id in unqueued_weakness_ids or (weakness.severity_score or 0.0) >= 45.0)
                ):
                    active_high_priority_inserts.append(new_task)

        # 4. Update backlog queue_position ONLY; never modify existing assigned_day values.
        head_items: List[DailyLearningTask] = [active_task] if active_task is not None else []
        remaining_surviving = [t for t in surviving_queue if t is not active_task]
        insert_set = set(active_high_priority_inserts)
        trailing_new = [t for t in newly_created if t not in insert_set]

        final_queue = head_items + active_high_priority_inserts + remaining_surviving + trailing_new
        for idx, task in enumerate(final_queue, start=1):
            task.queue_position = idx

        # Mark any open weakness that already has tasks (active/pending/completed) as GENERATED
        for weakness, _ in open_weaknesses:
            if queued_per_weakness[weakness.id] > 0 or max_step_by_weakness[weakness.id] > 0:
                weakness.generation_status = "GENERATED"

        self.db.commit()

        # Allocate Days 1-3 on initial roadmap creation (no-op if already allocated)
        allocated_initial = self.allocate_initial_days(user_id, count=3)

        logger.info(
            f"Refreshed learning plan for user {user_id}: "
            f"created={len(newly_created)}, cancelled={cancelled_count}, "
            f"total_queued={len(final_queue)}, allocated_initial={len(allocated_initial)}"
        )
        return {
            "success": True,
            "created": len(newly_created),
            "cancelled": cancelled_count,
            "total_queued": len(final_queue),
            "allocated_days": [t.assigned_day for t in allocated_initial],
        }

    def allocate_initial_days(self, user_id: UUID, count: int = 3) -> List[DailyLearningTask]:
        """Permanently assign Days 1..count if not already allocated. Never overwrites existing days."""
        allocated: List[DailyLearningTask] = []
        for day_num in range(1, count + 1):
            task = self.allocate_day(user_id, day_num)
            if task is not None:
                allocated.append(task)
        return allocated

    def allocate_day(self, user_id: UUID, target_day: int) -> Optional[DailyLearningTask]:
        """Permanently assign the next unallocated backlog task to target_day (idempotent).

        Uses the partial unique index uq_learning_tasks_user_assigned_day so concurrent
        workers can never assign two tasks to the same day.
        """
        if target_day < 1:
            return None

        existing = (
            self.db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.assigned_day == target_day,
            )
            .first()
        )
        if existing is not None:
            if existing.status != "CANCELLED":
                return existing
            # Release a cancelled legacy slot so a valid backlog task can fill this day
            existing.assigned_day = None
            self.db.flush()

        candidate = (
            self.db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.assigned_day.is_(None),
                DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            )
            .order_by(DailyLearningTask.queue_position.asc(), DailyLearningTask.created_at.asc())
            .first()
        )
        if candidate is None:
            return None

        candidate.assigned_day = target_day
        try:
            self.db.commit()
            self.db.refresh(candidate)
            return candidate
        except IntegrityError:
            self.db.rollback()
            return (
                self.db.query(DailyLearningTask)
                .filter(
                    DailyLearningTask.user_id == user_id,
                    DailyLearningTask.assigned_day == target_day,
                )
                .first()
            )

    def ensure_roadmap_expansion(self, user_id: UUID, current_day: int) -> int:
        """Persistently expand roadmap_displayed_days by +100 when approaching a 100-day boundary.

        Triggers at Day 95 -> 200, Day 195 -> 300, Day 295 -> 400, etc. (once per boundary).
        Does NOT allocate extra tasks.
        """
        profile = (
            self.db.query(UserLearningProfile)
            .filter(UserLearningProfile.user_id == user_id)
            .with_for_update()
            .first()
        )
        if profile is None:
            return 100

        displayed = max(100, int(profile.roadmap_displayed_days or 100))
        expanded = False
        while current_day >= displayed - 5:
            displayed += 100
            expanded = True

        if expanded:
            profile.roadmap_displayed_days = displayed
            self.db.commit()
        return displayed


def get_plan_service(db: Session) -> PlanService:
    """Factory returning a PlanService bound to a database session."""
    return PlanService(db)
