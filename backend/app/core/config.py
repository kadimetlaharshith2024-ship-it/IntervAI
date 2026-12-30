from typing import Literal, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator

class Settings(BaseSettings):
    PROJECT_NAME: str = "IntervAI"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/intervai"

    # Embedding Settings
    EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    EMBEDDING_DIMENSION: int = 384
    EMBEDDING_BATCH_SIZE: int = 16
    EMBEDDING_MAX_RETRIES: int = 3

    # Hybrid Retrieval Settings
    RAG_TOP_K_VECTOR: int = 5
    RAG_TOP_K_GRAPH: int = 8
    RAG_TOP_K_LEXICAL: int = 5
    RAG_TOP_K_FINAL: int = 6
    RAG_CONTEXT_TOKEN_BUDGET: int = 2048

    # Quality & Adaptive Thresholds (Part B7)
    RAG_DUPLICATE_SIMILARITY_THRESHOLD: float = 0.82
    RAG_GROUNDING_SCORE_MINIMUM: float = 0.65
    RAG_CLAIM_SIMILARITY_MINIMUM: float = 0.35
    ADAPTIVE_ROLLING_WINDOW_SIZE: int = 3
    ADAPTIVE_CLAIM_QUOTA_PERCENT: float = 0.20
    ADAPTIVE_PROJECT_QUOTA_PERCENT: float = 0.20
    ADAPTIVE_HIGH_SCORE_THRESHOLD: float = 75.0
    ADAPTIVE_LOW_SCORE_THRESHOLD: float = 50.0
    ADAPTIVE_MAX_CANDIDATE_RETRIES: int = 2
    ADAPTIVE_CANDIDATE_TIMEOUT_SECONDS: float = 25.0

    # Question Bank Coverage Threshold (Phase F)
    QUESTION_BANK_MIN_QUESTIONS_PER_LEVEL: int = 5

    # Interview-Level Difficulty Progression (Phase G)
    # Difficulty progression thresholds for next interview recommendation
    INTERVIEW_DIFFICULTY_PROMOTE_THRESHOLD: float = 80.0    # Score >= 80: promote difficulty
    INTERVIEW_DIFFICULTY_DEMOTE_THRESHOLD: float = 40.0     # Score <= 40: demote difficulty
    INTERVIEW_DIFFICULTY_MAINTAIN_RANGE: tuple = (40.0, 80.0)  # Maintain current difficulty
    INTERVIEW_MAX_DIFFICULTY: int = 5
    INTERVIEW_MIN_DIFFICULTY: int = 1
    DEFAULT_USER_LEVEL: int = 2
    MIN_QUESTION_LEVEL: int = 1
    MAX_QUESTION_LEVEL: int = 4  # L5 bank questions not yet calibrated to 2-3 min answers
    SKILL_SLOT_RAMP_OFFSETS: list[int] = [-1, 0, 1]
    SKILL_SLOT_MAX_SHIFT: int = 1  # Max shift per skill from session base (keeps band <= 2)
    TIER_2_SKILL_CATEGORIES: list[str] = [
        "hosting",
        "ide/editor",
        "markup/styling",
        "vcs tooling",
        "tools",
        "miscellaneous",
        "• relevant coursework",
    ]
    CORE_PROJECT_STACK_CATEGORIES: list[str] = [
        "framework",
        "backend",
        "database",
        "databases",
        "language",
        "languages",
        "ai/ml",
        "llm integration",
        "ai/ml service",
        "security",
        "core concept",
        "library",
        "runtime",
        "architecture",
        "frameworks, libraries & databases",
        "data structure/algorithm",
        "tool/devops",
        "cloud platform",
        "testing",
        "devops",
        "api",
    ]
    DEPLOYMENT_INFRA_CATEGORIES: list[str] = [
        "tool/devops",
        "cloud platform",
        "cloud & devops",
        "devops",
        "hosting",
        "vcs tooling",
        "ide/editor",
        "telephony/infrastructure",
    ]
    DATABASE_CATEGORIES: list[str] = [
        "database",
        "databases",
        "frameworks, libraries & databases",
    ]
    API_BACKEND_CATEGORIES: list[str] = [
        "backend",
        "framework",
        "api",
        "runtime",
    ]
    AI_ML_CATEGORIES: list[str] = [
        "ai/ml",
        "llm integration",
        "ai/ml service",
    ]
    SECURITY_ELIGIBLE_CATEGORIES: list[str] = [
        "security",
        "backend",
        "framework",
        "api",
        "database",
        "databases",
        "llm integration",
    ]
    TARGET_PROJECT_QUESTION_WORDS: int = 25
    MAX_PROJECT_QUESTION_WORDS: int = 35
    PROJECT_HISTORY_PROMPT_LIMIT: int = 10
    PROJECT_DUPLICATE_SIMILARITY_THRESHOLD: float = 0.80
    PROJECT_UPGRADE_MAX_RETRIES: int = 2
    EWMA_ALPHA: float = 0.3
    LEVEL_HYSTERESIS_MARGIN: float = 3.0
    LEVEL_THRESHOLDS: dict[int, tuple[float, float]] = {
        1: (0.0, 35.0),
        2: (35.0, 55.0),
        3: (55.0, 70.0),
        4: (70.0, 85.0),
        5: (85.0, 100.0),
    }
    MIN_EVALUATED_ANSWERS_FOR_LEVEL_UPDATE: int = 4
    MIN_EVALUATED_ANSWERS_EARLY_END: int = 4
    BACKGROUND_EVAL_MAX_WORKERS: int = 3
    EVAL_MAX_RETRIES: int = 3
    EVAL_RETRY_BACKOFF_SECONDS: float = 0.5

    # Offline Question Bank Seeding Settings
    SEED_TARGET_PER_SKILL_LEVEL: int = 30
    SEED_TOP_SKILLS_LIMIT: int = 40
    SEED_MIN_LEVEL: int = 2
    SEED_MAX_LEVEL: int = 4
    SEED_MAX_LLM_CALLS: int = 400
    SEED_BATCH_SIZE: int = 12
    SEED_MIN_KEY_POINTS: int = 2
    SEED_MAX_WORDS: int = 45
    SEED_NEAR_DUPLICATE_THRESHOLD: float = 0.82

    # Personalised Learning & Gamification Settings (Module L0 / L-O1..L-O6)
    LEARNING_WEAKNESS_THRESHOLD: float = 65.0
    LEARNING_IMPROVED_SCORE: float = 75.0
    LEARNING_MIN_SCORE_GAIN: float = 20.0
    LEARNING_MIN_TASKS_FOR_BADGE: int = 2
    LEARNING_TASK_PASS_SCORE: float = 55.0
    LEARNING_SAGA_MAP_MAX_NODES: int = 50
    LEARNING_DEFAULT_STEPS_PER_WEAKNESS: int = 3
    LEARNING_DEDUPE_LOOKBACK_TASKS: int = 30
    LEARNING_SIMILARITY_HISTORY_LIMIT: int = 10
    LEARNING_DUPLICATE_SIMILARITY_THRESHOLD: float = 0.80
    LEARNING_MAX_PROMPT_WORDS: int = 35
    LEARNING_TARGET_PROMPT_WORDS: int = 25
    LEARNING_UPGRADE_MAX_RETRIES: int = 2
    LEARNING_UPGRADE_MAX_WORKERS: int = 2
    LEARNING_DEFAULT_TIMEZONE: str = "Asia/Kolkata"
    STREAK_DAY_CUTOFF_HOUR: int = 3
    STREAK_PROTECTION_COST_EXP: int = 50
    STREAK_MAX_CONSECUTIVE_PROTECTED_DAYS: int = 1
    EXP_TASK_BASE: int = 25
    EXP_TASK_PERFECT_BONUS: int = 10
    EXP_IMPROVEMENT_BADGE: int = 150
    LEARNING_READING_TIMER_SECONDS: int = 90
    LEARNING_TASK_RETRY_COST_EXP: int = 40
    STREAK_MILESTONE_REWARDS: dict[int, tuple[int, str, str]] = {
        10: (100, "STREAK_10", "Consistency Starter"),
        25: (250, "STREAK_25", "Dedicated Learner"),
        50: (500, "STREAK_50", "Learning Champion"),
        75: (750, "STREAK_75", "Discipline Master"),
        100: (1200, "STREAK_100", "Elite Achiever"),
    }
    STREAK_POINTS_PER_DAY: int = 50
    EXP_TO_STREAK_POINTS_RATE: int = 10
    REWARDS_ACADEMIC_YEAR_NOTE: str = "Every Academic year the Rewards changes so WORK HARD TO CLAIM THEM"
    REWARDS_DIR: str = ""
    REWARDS_CATALOG: list[dict] = [
        {
            "code": "BADGE_GOOD_STARTER",
            "name": "Good Starter",
            "type": "badge",
            "cost_sp": 250,
            "min_days_hint": 5,
            "description": "First milestone badge for building early daily momentum.",
            "accent": "emerald",
            "image_unlocked": "badges/01_good_starter.png",
            "image_locked": "badges/01_good_starter_locked.png",
        },
        {
            "code": "BADGE_SPECIAL_FOCUS",
            "name": "Special Focus",
            "type": "badge",
            "cost_sp": 500,
            "min_days_hint": 10,
            "description": "Awarded for keeping consistent focus across study sessions.",
            "accent": "cyan",
            "image_unlocked": "badges/02_special_focus.png",
            "image_locked": "badges/02_special_focus_locked.png",
        },
        {
            "code": "BADGE_RISING_STAR",
            "name": "Rising Star",
            "type": "badge",
            "cost_sp": 1000,
            "min_days_hint": 18,
            "description": "Standout consistency badge for dedicated learners.",
            "accent": "sky",
            "image_unlocked": "badges/03_rising_star.png",
            "image_locked": "badges/03_rising_star_locked.png",
        },
        {
            "code": "BADGE_ELITE_STREAK",
            "name": "Elite Streak",
            "type": "badge",
            "cost_sp": 1750,
            "min_days_hint": 31,
            "description": "Proves a full month of steady interview preparation.",
            "accent": "violet",
            "image_unlocked": "badges/04_elite_streak.png",
            "image_locked": "badges/04_elite_streak_locked.png",
        },
        {
            "code": "BADGE_CONSISTENCY_PRO",
            "name": "Consistency Pro",
            "type": "badge",
            "cost_sp": 2500,
            "min_days_hint": 44,
            "description": "Earned by learners who turn daily practice into habit.",
            "accent": "indigo",
            "image_unlocked": "badges/05_consistency_pro.png",
            "image_locked": "badges/05_consistency_pro_locked.png",
        },
        {
            "code": "BADGE_DISCIPLINE_MASTER",
            "name": "Discipline Master",
            "type": "badge",
            "cost_sp": 3750,
            "min_days_hint": 67,
            "description": "Advanced mastery badge on the road to exclusive merch.",
            "accent": "amber",
            "image_unlocked": "badges/06_discipline_master.png",
            "image_locked": "badges/06_discipline_master_locked.png",
        },
        {
            "code": "BADGE_GRAND_LEGEND",
            "name": "Grand Legend",
            "type": "badge",
            "cost_sp": 4500,
            "min_days_hint": 81,
            "description": "Pre-merch legend tier for unwavering consistency.",
            "accent": "rose",
            "image_unlocked": "badges/07_grand_legend.png",
            "image_locked": "badges/07_grand_legend_locked.png",
        },
        {
            "code": "MERCH_TSHIRT",
            "name": "IntervAI T-Shirt",
            "type": "merch",
            "cost_sp": 5500,
            "min_days_hint": 100,
            "description": "Exclusive IntervAI T-shirt (requires ~100 days of practice).",
            "accent": "amber",
            "image_front": "t-shirt_front.png",
            "image_back": "t-shirt_back.png",
            "video_360": "t-shirt_360.mp4",
        },
        {
            "code": "MERCH_HOODIE",
            "name": "IntervAI Hoodie",
            "type": "merch",
            "cost_sp": 9350,
            "min_days_hint": 170,
            "description": "Limited IntervAI Hoodie (requires ~170 days of practice).",
            "accent": "purple",
            "image_front": "hoodie_front.png",
            "image_back": "hoodie_back.png",
            "video_360": "hoodie_360.mp4",
        },
    ]
    MILESTONE_BONUS_ONCE_PER_USER: bool = True
    RECOVERY_DOUBLE_TASK_MONTHLY_LIMIT: int = 1

    # Latency Budget & Retry Limits (Phase 1.6 Job Architecture)
    TOTAL_QUESTION_DEADLINE_SECONDS: float = 45.0
    GENERATION_JOB_TIMEOUT_SECONDS: float = 45.0
    HTTP_WAIT_SECONDS: float = 15.0
    LLM_REQUEST_TIMEOUT: float = 20.0
    MIN_LLM_CALL_BUDGET: float = 2.5
    MAX_CANDIDATE_ATTEMPTS: int = 2
    MAX_INTERNAL_RAG_ATTEMPTS: int = 2

    # Feature Flags (Part C)
    PREFETCH_ENABLED: bool = True
    ADAPTIVE_SELECTION_ENABLED: bool = False  # Per-question adaptive selection (Phase 7.4) - DISABLED by default
    PROJECT_POOL_TIERS_ENABLED: bool = False  # Project pool tiers - DISABLED by default

    # Session Abandonment Settings
    SESSION_ABANDONMENT_HOURS: int = 24  # Hours of inactivity before marking IN_PROGRESS session as ABANDONED
    SESSION_ABANDONMENT_CHECK_INTERVAL_MINUTES: int = 60  # How often to run the abandonment check

    # LLM Settings
    LLM_PROVIDER: Literal["gemini", "openai", "mock", "fake", "fake_contract"] = Field(
        default="gemini",
        description="Active LLM provider. 'mock' and 'fake' are restricted to automated test suites."
    )
    LLM_MODEL_NAME: str = "gemini-3.1-flash-lite"
    LLM_API_KEY: str = Field(default="", description="API key for the selected provider")
    LLM_TEMPERATURE: float = 0.2
    LLM_TIMEOUT_SECONDS: float = 20.0
    LLM_MAX_OUTPUT_TOKENS: int = 2048
    LLM_MAX_RETRIES: int = 3

    # Dedicated Model & Token Controls (Part A6)
    GENERATION_MODEL: Optional[str] = Field(
        default=None,
        description="Dedicated model name for question generation. If unset, falls back to LLM_MODEL_NAME."
    )
    EVALUATION_MODEL: Optional[str] = Field(
        default=None,
        description="Dedicated model name for answer evaluation. If unset, falls back to LLM_MODEL_NAME."
    )
    GENERATION_MAX_OUTPUT_TOKENS: Optional[int] = Field(
        default=None,
        description="Max output tokens for question generation (typically lower). If unset, falls back to LLM_MAX_OUTPUT_TOKENS."
    )
    EVALUATION_MAX_OUTPUT_TOKENS: Optional[int] = Field(
        default=None,
        description="Max output tokens for answer evaluation. If unset, falls back to LLM_MAX_OUTPUT_TOKENS."
    )
    # Optional retrieval top-k overrides (aliases for RAG_TOP_K_*)
    RAG_VECTOR_TOP_K: Optional[int] = None
    RAG_BM25_TOP_K: Optional[int] = None
    RAG_FINAL_TOP_K: Optional[int] = None

    # Environment
    ENVIRONMENT: Literal["development", "test", "production"] = "development"

    # Auth & JWT Settings
    JWT_SECRET_KEY: str = Field(
        default="dev-insecure-jwt-secret-key-change-in-production-intervai-auth-2026",
        description="Secret key for JWT encoding and signature verification"
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

    # CORS Allowed Origins
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ]

    # Rate Limiting Settings (Phase 7.3)
    RATE_LIMITING_ENABLED: bool = True
    RATE_LIMIT_NEXT_QUESTION_PER_MIN: int = 20
    RATE_LIMIT_EVALUATION_PER_MIN: int = 25
    RATE_LIMIT_RESUME_UPLOAD_PER_MIN: int = 15

    # Section Assessment Configuration (Phase 1)
    # Only these sections are assessable for interview question generation
    ASSESSABLE_SECTIONS: list[str] = ["skills", "projects"]
    # Non-assessable sections (stored for context only, never used for questions)
    NON_ASSESSABLE_SECTIONS: list[str] = [
        "education", "certifications", "achievements", "languages", 
        "leadership", "summary", "experience", "publications", 
        "patents", "header", "contact"
    ]
    # Feature flag: include experience section (default false)
    INCLUDE_EXPERIENCE: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="allow")

    @field_validator("LLM_REQUEST_TIMEOUT")
    @classmethod
    def validate_llm_request_timeout(cls, v: float) -> float:
        if v < 10.0:
            raise ValueError(
                f"LLM_REQUEST_TIMEOUT must be at least 10.0s to satisfy Google GenAI SDK contract, got {v}s"
            )
        return v

    def validate_startup_configuration(self) -> None:
        """
        Validates critical configuration at application startup.
        Fails safely if production configuration uses default secrets or missing provider keys.
        """
        if self.ENVIRONMENT == "production":
            insecure_secret = "dev-insecure-jwt-secret-key-change-in-production-intervai-auth-2026"
            if not self.JWT_SECRET_KEY or self.JWT_SECRET_KEY == insecure_secret:
                raise ValueError(
                    "Production configuration error: JWT_SECRET_KEY must be set to a secure, "
                    "non-default secret in production environments."
                )
            if self.LLM_PROVIDER in ["gemini", "openai"] and not self.LLM_API_KEY:
                raise ValueError(
                    f"Production configuration error: LLM_API_KEY must be configured "
                    f"for provider '{self.LLM_PROVIDER}' in production."
                )

settings = Settings()