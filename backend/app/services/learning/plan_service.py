"""Circular LRU learning plan builder and hybrid post-interview updater."""

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.learning import DailyLearningTask, UserWeakness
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
        resolved_max_queue = (
            max_queue_size
            if max_queue_size is not None
            else getattr(settings, "LEARNING_SAGA_MAP_MAX_NODES", 20)
        )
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

        # 1. Cancel PENDING tasks belonging to resolved (IMPROVED) weaknesses; keep ACTIVE/COMPLETED untouched
        existing_queue = (
            self.db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            )
            .order_by(DailyLearningTask.queue_position.asc())
            .all()
        )
        cancelled_count = 0
        surviving_queue: List[DailyLearningTask] = []
        active_task: Optional[DailyLearningTask] = None

        for task in existing_queue:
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

        # 3. Circular LRU interleaving: sort weaknesses by priority bucket, oldest practiced, tier, canonical name
        ordered_weaknesses = sorted(
            open_weaknesses,
            key=lambda pair: (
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

        # Build new tasks round-robin (1 step per weakness per round) until quota or max_queue_size
        newly_created: List[DailyLearningTask] = []
        active_high_priority_inserts: List[DailyLearningTask] = []

        for round_idx in range(1, resolved_steps + 1):
            for weakness, skill in ordered_weaknesses:
                if len(surviving_queue) + len(newly_created) >= resolved_max_queue:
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
                    continue

                new_task = DailyLearningTask(
                    user_id=user_id,
                    weakness_id=weakness.id,
                    skill_id=skill.id,
                    queue_position=9999,
                    step_index=step_index,
                    task_family=chosen_family,
                    task_type="micro_explanation",
                    subtopic_key=weakness.subtopic_key,
                    difficulty=target_diff,
                    source=payload["source"],
                    source_question_id=payload["source_question_id"],
                    slot_status="READY",
                    version=1,
                    title=payload["title"],
                    concept_brief=payload["concept_brief"],
                    prompt_text=payload["prompt_text"],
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

                # Prioritize high-severity brand-new round-1 weaknesses right behind any ACTIVE head task
                if round_idx == 1 and (weakness.severity_score or 0.0) >= 45.0 and surviving_queue:
                    active_high_priority_inserts.append(new_task)

        # 4. Assemble ordered queue: ACTIVE head (if any) -> high-priority new inserts -> remaining surviving -> rest new
        head_items: List[DailyLearningTask] = [active_task] if active_task is not None else []
        remaining_surviving = [t for t in surviving_queue if t is not active_task]
        insert_set = set(active_high_priority_inserts)
        trailing_new = [t for t in newly_created if t not in insert_set]

        final_queue = head_items + active_high_priority_inserts + remaining_surviving + trailing_new
        for idx, task in enumerate(final_queue, start=1):
            task.queue_position = idx

        self.db.commit()
        logger.info(
            f"Refreshed learning plan for user {user_id}: "
            f"created={len(newly_created)}, cancelled={cancelled_count}, total_queued={len(final_queue)}"
        )
        return {
            "success": True,
            "created": len(newly_created),
            "cancelled": cancelled_count,
            "total_queued": len(final_queue),
        }


def get_plan_service(db: Session) -> PlanService:
    """Factory returning a PlanService bound to a database session."""
    return PlanService(db)
