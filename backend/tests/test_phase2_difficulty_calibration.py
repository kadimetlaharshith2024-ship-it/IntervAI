import pytest
from app.services.rag.validator import IndependentGroundingValidator
from app.schemas.rag import QuestionOutputSchema


class TestPhase2DifficultyCalibration:
    """
    Phase 2.1 & 2.2: Per-level question shapes, word-caps, and difficulty estimator calibration.
    Target: >= 80% overall exact match, >= 60% L5 exact match across 50 hand-written questions.
    """

    CALIBRATED_QUESTIONS = [
        # --- Level 1: Fundamentals / Concepts (<= 25 words) ---
        (1, "What is the primary role of an index in PostgreSQL?"),
        (1, "How does Docker container isolation fundamentally work using Linux namespaces?"),
        (1, "What is the core distinction between an optimistic and pessimistic lock?"),
        (1, "What does the ACID atomicity property guarantee during database transactions?"),
        (1, "What is the difference between TCP and UDP at the transport layer?"),
        (1, "What is the purpose of an interface in TypeScript?"),
        (1, "How does garbage collection fundamentally identify unreachable objects in the JVM?"),
        (1, "What is the role of the foreign key constraint in relational databases?"),
        (1, "What is the fundamental difference between symmetric and asymmetric encryption?"),
        (1, "What is the primary purpose of a reverse proxy in web architecture?"),

        # --- Level 2: Application to Concrete Project Context (<= 35 words) ---
        (2, "How did you use Redis to manage candidate session state in the mock interview service?"),
        (2, "In your e-commerce project, how does the payment service coordinate with the inventory database during checkout?"),
        (2, "How do you structure the FastAPI routing to handle multipart resume file uploads?"),
        (2, "How did you configure SQLAlchemy connection pooling to support the background evaluation workers in your project?"),
        (2, "In your analytics pipeline, how does Celery distribute incoming event processing tasks to worker nodes?"),
        (2, "How did you structure the schema migration in Alembic when adding the new relationship tables?"),
        (2, "How does your frontend React application pass the JWT bearer token to authenticated backend API endpoints?"),
        (2, "In your notification service, how did you integrate RabbitMQ to handle asynchronous user emails?"),
        (2, "How do you use Docker Compose to spin up local development dependencies for PostgreSQL and Redis?"),
        (2, "How does the document parser extract raw text from PDF files in your resume processing pipeline?"),

        # --- Level 3: Implementation, Build & Debug Scenarios (<= 40 words) ---
        (3, "How would you implement idempotent retry logic for failed payment webhook notifications with exponential backoff and jitter?"),
        (3, "How would you debug a database connection leak occurring under high concurrency in a FastAPI connection pool?"),
        (3, "How would you handle boundary edge cases when parsing malformed or truncated multi-page PDF resumes?"),
        (3, "How would you implement atomic multi-table state updates in PostgreSQL ensuring rollbacks on partial network failures?"),
        (3, "How would you write a unit test to verify race conditions in a concurrent in-memory rate limiter?"),
        (3, "How would you optimize a slow database query plan suffering from a sequential scan on a 10-million-row table?"),
        (3, "How would you implement safe cache invalidation when a user profile update occurs across replicated Redis nodes?"),
        (3, "How would you detect and resolve thread deadlocks in a concurrent background task processing queue?"),
        (3, "How would you structure error handling to catch unhandled async exceptions without crashing the ASGI worker process?"),
        (3, "How would you implement a sliding-window rate limiter using Redis sorted sets and atomic pipelined commands?"),

        # --- Level 4: Architecture, System Boundaries & Trade-offs (<= 50 words) ---
        (4, "How would you design the component boundaries between the synchronous question-serving API and the asynchronous answer evaluation pipeline, and what trade-offs exist between latency and throughput?"),
        (4, "What architectural trade-offs would you evaluate between horizontal database read-replicas and a distributed Redis caching layer for a high-read candidate dashboard?"),
        (4, "How would you design the security boundary and token lifecycle for an API gateway serving public web clients and internal microservices?"),
        (4, "How would you design an event-driven ingestion pipeline handling 50,000 resumes per hour, and what trade-offs govern choosing Kafka over SQS?"),
        (4, "What architectural trade-offs exist between synchronous gRPC calls and asynchronous message queues for inter-service communication in a distributed interview platform?"),
        (4, "How would you architect horizontal auto-scaling and resource isolation for GPU-intensive embedding generation workers under bursty traffic?"),
        (4, "What trade-offs would you evaluate between single-tenant and multi-tenant database schemas for an enterprise B2B hiring platform?"),
        (4, "How would you design a distributed session management system across multiple geographic cloud regions, and what architectural trade-offs govern data replication latency?"),
        (4, "How would you structure service decoupling and failure domain boundaries to prevent an analytics service outage from impacting core interview delivery?"),
        (4, "What architectural trade-offs exist between database connection pooling via PgBouncer versus client-side connection pooling in high-concurrency microservices?"),

        # --- Level 5: Failure Scenarios, Competing Constraints & Defend Decisions (<= 55 words) ---
        (5, "During a cascading network partition between your primary database and read replicas, how would you defend choosing eventual consistency over strict availability under competing latency and data integrity constraints?"),
        (5, "In an incident where downstream LLM latency spikes to 15 seconds during peak interviews, defend your architectural strategy for shedding load while preserving active candidate sessions under strict SLA constraints."),
        (5, "When an unrecoverable split-brain condition threatens distributed cluster state, defend your automated failover protocol against data corruption given competing requirements for zero data loss and immediate recovery."),
        (5, "Under an adversarial prompt injection campaign threatening evaluator integrity, how would you defend a multi-stage defense-in-depth architecture despite its added processing latency and infrastructure costs?"),
        (5, "During a regional cloud outage with partial data synchronization, defend your decision to halt candidate evaluations rather than risk inconsistent scoring under competing fairness and uptime constraints."),
        (5, "In a failure scenario where cache invalidation fails silently under heavy write load, defend your architectural strategy to detect stale data and recover consistency without taking the platform offline."),
        (5, "When memory pressure causes cascading worker OOM kills during bulk vector re-indexing, defend your decision to throttle user requests under competing throughput and availability constraints."),
        (5, "During an active database deadlock incident on candidate scorecards, defend your strategy to resolve locked transactions while balancing immediate candidate responsiveness against long-term transactional auditability."),
        (5, "In an outage where message queue backpressure threatens ingestion node crash, defend your fallback shed-and-spill strategy against competing data durability and real-time processing constraints."),
        (5, "Under extreme database skew where hot candidate records cause uneven node degradation, defend your re-partitioning strategy under competing constraints of minimal migration downtime and cluster rebalancing stability.")
    ]

    def test_calibrated_difficulty_estimator_accuracy(self):
        """
        Verify difficulty estimator achieves >= 80% overall accuracy and >= 60% L5 accuracy.
        """
        validator = IndependentGroundingValidator()
        total = len(self.CALIBRATED_QUESTIONS)
        correct_overall = 0
        l5_total = 0
        l5_correct = 0

        failures = []

        for expected_lvl, q_text in self.CALIBRATED_QUESTIONS:
            assessed_lvl = validator.estimate_difficulty_level(q_text)
            if expected_lvl == 5:
                l5_total += 1
                if assessed_lvl == 5:
                    l5_correct += 1

            if assessed_lvl == expected_lvl:
                correct_overall += 1
            else:
                failures.append(f"Expected L{expected_lvl}, got L{assessed_lvl}: '{q_text}'")

        overall_accuracy = correct_overall / total
        l5_accuracy = l5_correct / l5_total if l5_total else 0.0

        failure_report = "\n".join(failures)
        assert overall_accuracy >= 0.80, (
            f"Overall accuracy {overall_accuracy:.2%} is below 80% threshold ({correct_overall}/{total}).\n"
            f"Failures:\n{failure_report}"
        )
        assert l5_accuracy >= 0.60, (
            f"Level 5 accuracy {l5_accuracy:.2%} is below 60% threshold ({l5_correct}/{l5_total}).\n"
            f"Failures:\n{failure_report}"
        )

    def test_validator_rejects_word_count_exceeded_for_level(self):
        """
        Phase 2.1: Validator rejects questions that exceed the per-level word caps.
        L1 <= 25, L2 <= 35, L3 <= 40, L4 <= 50, L5 <= 55 words.
        """
        validator = IndependentGroundingValidator()

        # 30-word Level 1 question (exceeds cap of 25)
        long_l1 = (
            "What is the fundamental architectural principle and operational design behind how PostgreSQL manages "
            "write-ahead logging on disk storage, and why is this mechanism essential for system crash recovery?"
        )
        q_schema = QuestionOutputSchema(
            question=long_l1,
            category="Fundamentals",
            difficulty=1,
            evidence_ids=["ev_1"],
            evidence_text="PostgreSQL WAL",
            rationale="Test L1 word cap",
            grounding_score=0.9,
            relevance_score=0.9,
            technical_quality_score=0.9,
            trace_id="trc_l1_test"
        )

        resolved_ev = {"ev_1": {"text": "PostgreSQL uses write-ahead logging (WAL) for durability.", "source_type": "chunk"}}

        is_valid, msg, details = validator.validate(
            question=q_schema,
            allowed_projects=[],
            allowed_entities=["PostgreSQL"],
            resolved_evidence_items=resolved_ev,
            existing_questions=[],
            available_claims={},
            available_relationships={}
        )

        assert is_valid is False
        assert details.get("code") == "word_count_exceeded"
        assert "exceeds maximum word cap" in msg

    def test_validator_rejects_stacked_tradeoffs_on_levels_1_to_3(self):
        """
        Phase 2.1: Questions on L1-L3 must NOT have stacked 'and what trade-offs...' clauses.
        """
        validator = IndependentGroundingValidator()

        stacked_l2 = "How did you use Redis in your project, and what trade-offs did you evaluate?"
        q_schema = QuestionOutputSchema(
            question=stacked_l2,
            category="Implementation",
            difficulty=2,
            evidence_ids=["ev_1"],
            evidence_text="Redis caching",
            rationale="Test stacked trade-offs",
            grounding_score=0.9,
            relevance_score=0.9,
            technical_quality_score=0.9,
            trace_id="trc_l2_test"
        )
        resolved_ev = {"ev_1": {"text": "Used Redis for caching session data.", "source_type": "chunk"}}

        is_valid, msg, details = validator.validate(
            question=q_schema,
            allowed_projects=[],
            allowed_entities=["Redis"],
            resolved_evidence_items=resolved_ev,
            existing_questions=[],
            available_claims={},
            available_relationships={}
        )

        assert is_valid is False
        assert details.get("code") == "stacked_tradeoffs_forbidden"
