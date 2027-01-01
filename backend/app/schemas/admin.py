from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ShortlistSummary(BaseModel):
    id: UUID
    title: str
    criteria_json: Dict[str, Any] = Field(default_factory=dict)
    matched_count: int = 0
    matched_user_ids: List[str] = Field(default_factory=list)
    created_at: datetime


class ScoreDistributionBucket(BaseModel):
    label: str
    min_score: float
    max_score: Optional[float] = None
    count: int = 0
    percentage: float = 0.0


class ActivityTrendPoint(BaseModel):
    date: date
    active_students: int = 0
    login_count: int = 0
    learning_count: int = 0
    interview_count: int = 0


class MonthlyActivityTrendResponse(BaseModel):
    year: int
    month: int
    month_label: str
    days_in_month: int
    total_student_days: int = 0
    available_years: List[int] = Field(default_factory=list)
    points: List[ActivityTrendPoint] = Field(default_factory=list)


class ProfileCompletionSummary(BaseModel):
    completed_students: int = 0
    incomplete_students: int = 0
    completion_percentage: float = 0.0


class KnowledgeGapItem(BaseModel):
    subtopic_key: str
    subtopic_display: str
    skill_name: Optional[str] = None
    student_count: int = 0
    percentage: float = 0.0


class PlacementReadinessSummary(BaseModel):
    total_students: int = 0
    placement_ready_students: int = 0
    placement_ready_percentage: float = 0.0
    criteria_description: str = ""


class AdminOverviewResponse(BaseModel):
    total_users: int = 0
    daily_users: int = 0
    active_users: int = 0
    avg_score: Optional[float] = None
    total_completed_interviews: int = 0
    recent_shortlistings: List[ShortlistSummary] = Field(default_factory=list)
    score_distribution: List[ScoreDistributionBucket] = Field(default_factory=list)
    activity_trend_7d: List[ActivityTrendPoint] = Field(default_factory=list)
    activity_trend_30d: List[ActivityTrendPoint] = Field(default_factory=list)
    profile_completion: ProfileCompletionSummary = Field(default_factory=ProfileCompletionSummary)
    common_knowledge_gaps: List[KnowledgeGapItem] = Field(default_factory=list)
    placement_readiness: PlacementReadinessSummary = Field(default_factory=PlacementReadinessSummary)


class AdminBadgeItem(BaseModel):
    badge_code: str
    badge_name: str
    category: str
    awarded_at: datetime
    image_url: Optional[str] = None


class AdminInterviewScoreItem(BaseModel):
    session_id: UUID
    overall_score: Optional[float] = None
    status: str
    completed_questions: int = 0
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class AdminStudentSummary(BaseModel):
    id: UUID
    full_name: str
    email: str
    created_at: datetime
    last_login_at: Optional[datetime] = None
    profile_completed: bool = False
    reg_number: Optional[str] = None
    cgpa: Optional[float] = None
    tenth_percentage: Optional[float] = None
    twelfth_percentage: Optional[float] = None
    active_backlogs: Optional[int] = None
    completed_interviews: int = 0
    avg_score: Optional[float] = None
    highest_score: Optional[float] = None
    current_streak: int = 0
    longest_streak: int = 0
    exp_balance: int = 0
    streak_points: int = 0
    badges_count: int = 0


class AdminLearningProgress(BaseModel):
    completed_tasks: int = 0
    pending_tasks: int = 0
    open_weaknesses: int = 0
    active_days_recent: int = 0
    last_activity_date: Optional[date] = None


class AdminStudentDetailResponse(BaseModel):
    student: AdminStudentSummary
    interviews: List[AdminInterviewScoreItem] = Field(default_factory=list)
    badges: List[AdminBadgeItem] = Field(default_factory=list)
    learning_progress: AdminLearningProgress


class AdminStudentsListResponse(BaseModel):
    total_students: int = 0
    top_performer: Optional[AdminStudentSummary] = None
    top_streak: Optional[AdminStudentSummary] = None
    top_exp: Optional[AdminStudentSummary] = None
    students: List[AdminStudentSummary] = Field(default_factory=list)


class ShortlistFilterRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=255)
    min_avg_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    min_cgpa: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    min_twelfth_percentage: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    min_tenth_percentage: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    no_active_backlogs: bool = False


class ShortlistPreviewResponse(BaseModel):
    matched_count: int = 0
    criteria_json: Dict[str, Any] = Field(default_factory=dict)
    students: List[AdminStudentSummary] = Field(default_factory=list)


class ShortlistSaveResponse(BaseModel):
    shortlisting: ShortlistSummary
    students: List[AdminStudentSummary] = Field(default_factory=list)


class ShortlistHistoryResponse(BaseModel):
    shortlistings: List[ShortlistSummary] = Field(default_factory=list)


class ShortlistRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)


class ShortlistDetailResponse(BaseModel):
    shortlisting: ShortlistSummary
    eligible_students: List[AdminStudentSummary] = Field(default_factory=list)
    ineligible_count: int = 0
    deleted_count: int = 0


class IncompleteStudentsResponse(BaseModel):
    total_incomplete: int = 0
    students: List[AdminStudentSummary] = Field(default_factory=list)
