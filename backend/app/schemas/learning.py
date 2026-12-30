from datetime import date, datetime
from typing import Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class MCQQuestion(BaseModel):
    question: str
    options: List[str]
    correct_index: int
    explanation: str
    difficulty_tier: Optional[str] = None


class MCQResult(BaseModel):
    question_index: int
    question: str
    user_answer: str
    correct_answer: str
    is_correct: bool
    explanation: str
    difficulty_tier: Optional[str] = None


class LearningWeaknessSummary(BaseModel):
    id: UUID
    skill_id: int
    skill_name: str
    subtopic_key: str
    subtopic_display: str
    severity_score: float
    priority_score: float
    occurrence_count: int
    status: str
    generation_status: str = "PENDING"
    identified_gaps: List[str] = Field(default_factory=list)


class LearningTaskSummary(BaseModel):
    id: UUID
    weakness_id: Optional[UUID] = None
    skill_id: int
    skill_name: str
    queue_position: int
    assigned_day: Optional[int] = None
    step_index: int
    task_family: str
    subtopic_key: str
    difficulty: int
    source: str
    title: str
    teaching_paragraph_1: str = ""
    teaching_paragraph_2: str = ""
    mcq_questions: List[MCQQuestion] = Field(default_factory=list)
    expected_key_points: List[str] = Field(default_factory=list)
    status: str
    content_status: str = "PENDING"
    attempts_count: int
    last_attempt_score: Optional[float] = None
    completed_at: Optional[datetime] = None
    exp_awarded: int = 0
    reading_timer_seconds: int = 90
    retry_cost_exp: int = 40


class UserBadgeSummary(BaseModel):
    id: UUID
    badge_code: str
    badge_name: str
    category: str
    context_key: str
    metadata_json: dict = Field(default_factory=dict)
    awarded_at: datetime


class ExpTransactionSummary(BaseModel):
    id: UUID
    delta_exp: int
    balance_after: int
    tx_type: str
    reference_id: Optional[str] = None
    description: str
    created_at: datetime


class DailyActivitySummary(BaseModel):
    activity_local_date: date
    activity_type: str
    streak_cycle_id: int
    streak_day_number: int
    task_id: Optional[UUID] = None
    exp_delta: int


class StreakSummary(BaseModel):
    exp_balance: int = 0
    streak_points: int = 0
    current_streak: int = 0
    longest_streak: int = 0
    streak_cycle_id: int = 1
    recoverable_streak: int = 0
    recoverable_missed_date: Optional[date] = None
    last_activity_local_date: Optional[date] = None
    user_timezone: str = "Asia/Kolkata"
    auto_streak_protection: bool = True


class TodayLearningTaskResponse(BaseModel):
    has_task: bool
    task: Optional[LearningTaskSummary] = None
    completed_today: bool = False
    queue_remaining: int = 0
    open_weaknesses_count: int = 0
    displayed_days: int = 100
    current_day: int = 1
    evaluation_in_progress: bool = False
    content_generating: bool = False
    allocation_pending: bool = False
    pipeline_pending: bool = False
    protection_notice: Optional[str] = None
    streak_summary: StreakSummary = Field(default_factory=StreakSummary)


class LearningPlanResponse(BaseModel):
    active_or_next: Optional[LearningTaskSummary] = None
    pending_tasks: List[LearningTaskSummary] = Field(default_factory=list)
    completed_recent: List[LearningTaskSummary] = Field(default_factory=list)
    weaknesses: List[LearningWeaknessSummary] = Field(default_factory=list)
    displayed_days: int = 100
    current_day: int = 1
    evaluation_in_progress: bool = False
    content_generating: bool = False
    allocation_pending: bool = False
    pipeline_pending: bool = False


class LearningTaskSubmitRequest(BaseModel):
    user_response: Optional[str] = Field(default="", max_length=4000)
    mcq_answers: List[Dict] = Field(default_factory=list)
    idempotency_key: str = Field(..., min_length=1, max_length=128)


class LearningTaskSubmitResponse(BaseModel):
    task_id: UUID
    attempt_id: UUID
    score: float
    passed: bool
    task_status: str
    feedback: str
    missing_points: List[str] = Field(default_factory=list)
    mcq_results: List[MCQResult] = Field(default_factory=list)
    idempotent_replay: bool = False
    exp_awarded: int = 0
    streak_points_awarded: int = 0
    streak_points: int = 0
    current_streak: int = 0
    longest_streak: int = 0
    exp_balance: int = 0
    protection_notice: Optional[str] = None
    unlocked_badges: List[UserBadgeSummary] = Field(default_factory=list)
    stars_earned: int = 0
    correct_count: int = 0
    retry_cost_exp: int = 40
    can_retry: bool = False


class RetryTaskResponse(BaseModel):
    task: LearningTaskSummary
    exp_spent: int
    exp_balance: int
    notice: str


class LearningHistoryResponse(BaseModel):
    streak_summary: StreakSummary
    transactions: List[ExpTransactionSummary] = Field(default_factory=list)
    daily_activity: List[DailyActivitySummary] = Field(default_factory=list)
    badges: List[UserBadgeSummary] = Field(default_factory=list)


class LearningPreferencesUpdateRequest(BaseModel):
    user_timezone: Optional[str] = Field(default=None, min_length=1, max_length=64)
    auto_streak_protection: Optional[bool] = None


class StreakRefillResponse(BaseModel):
    streak_summary: StreakSummary
    exp_spent: int
    notice: str


class PeerPinSummary(BaseModel):
    label: str
    initials: str
    color: str
    day_node: int
    is_milestone_node: bool = False
    best_score: float = 0.0


class LearningPeersResponse(BaseModel):
    max_nodes: int
    current_user_day: int
    peers: List[PeerPinSummary] = Field(default_factory=list)
    leaderboard_by_day: Dict[int, List[PeerPinSummary]] = Field(default_factory=dict)


class SessionLearningSummaryResponse(BaseModel):
    session_id: UUID
    weaknesses_count: int = 0
    queue_total: int = 0
    weaknesses: List[LearningWeaknessSummary] = Field(default_factory=list)
    newly_unlocked_badges: List[UserBadgeSummary] = Field(default_factory=list)


class RewardCatalogItem(BaseModel):
    code: str
    name: str
    type: str
    cost_sp: int
    min_days_hint: int
    description: str
    accent: str = "amber"
    redeemed: bool = False
    redeemed_at: Optional[datetime] = None
    can_afford: bool = False
    image_front_url: Optional[str] = None
    image_back_url: Optional[str] = None
    badge_image_url: Optional[str] = None
    badge_locked_image_url: Optional[str] = None
    video_360_url: Optional[str] = None
    has_video: bool = False


class StreakPointTransactionSummary(BaseModel):
    id: UUID
    delta_sp: int
    balance_after: int
    tx_type: str
    reference_id: Optional[str] = None
    description: str
    created_at: datetime


class RewardsCatalogResponse(BaseModel):
    streak_summary: StreakSummary
    exp_to_sp_rate: int = 10
    streak_points_per_day: int = 50
    academic_year_note: str
    rewards: List[RewardCatalogItem] = Field(default_factory=list)
    recent_transactions: List[StreakPointTransactionSummary] = Field(default_factory=list)


class ConvertExpRequest(BaseModel):
    exp_amount: int = Field(..., gt=0)
    idempotency_key: str = Field(..., min_length=1, max_length=128)


class ConvertExpResponse(BaseModel):
    streak_summary: StreakSummary
    exp_spent: int
    streak_points_gained: int
    notice: str


class RedeemRewardRequest(BaseModel):
    reward_code: str = Field(..., min_length=1, max_length=80)


class RedeemRewardResponse(BaseModel):
    streak_summary: StreakSummary
    reward_code: str
    reward_name: str
    cost_sp: int
    notice: str