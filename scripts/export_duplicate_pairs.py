import csv
import re
import sys
import numpy as np
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(backend_dir))

from app.core.database import SessionLocal
from app.models.interview import InterviewQuestion
from app.services.rag.embedding_service import embedding_service
from app.services.rag.retrievers import cosine_similarity

TEMPLATE_PHRASES = [
    r"^(?:in\s+your\s+[\w\s-]+?,\s*)?how\s+would\s+you\s+(?:approach\s+)?(?:designing|design|implementing|implement|architecting|architect|evaluating|evaluate|handling|handle|structuring|structure)\s+",
    r"^what\s+(?:architectural\s+)?trade-?offs?\s+(?:would\s+you\s+evaluate\s+when|govern\s+the|exist\s+between)\s+",
    r"^during\s+a\s+cascading\s+failure\s+and\s+network\s+partition(?:\s+under\s+extreme\s+database\s+skew)?,\s+how\s+would\s+you\s+defend\s+your\s+",
    r"^under\s+competing\s+latency\s+constraints\s+during\s+an\s+active\s+incident,\s+how\s+would\s+you\s+defend\s+your\s+",
    r"^when\s+facing\s+a\s+split-brain\s+condition\s+and\s+blast\s+radius\s+propagation,\s+how\s+would\s+you\s+defend\s+your\s+",
    r"^walk\s+me\s+through\s+(?:how\s+you\s+|your\s+)?",
    r"^explain\s+(?:how\s+you\s+|how\s+to\s+|the\s+concrete\s+mechanics\s+of\s+)",
    r"^how\s+did\s+you\s+(?:implement|architect|design|handle|structure)\s+",
    r"^can\s+you\s+describe\s+(?:the\s+approach\s+to\s+|how\s+you\s+)",
    r"^what\s+is\s+your\s+approach\s+to\s+",
]

def strip_template_phrases(text: str) -> str:
    cleaned = text.strip()
    for pattern in TEMPLATE_PHRASES:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE).strip()
    # If stripping removed almost everything, fall back to original
    if len(cleaned.split()) < 3:
        return text.strip()
    return cleaned

def main():
    db = SessionLocal()
    try:
        questions = db.query(InterviewQuestion).filter(InterviewQuestion.question_text.isnot(None)).all()
        q_texts = [q.question_text.strip() for q in questions if len(q.question_text.strip()) > 10]
        # De-duplicate identical strings
        q_texts = list(dict.fromkeys(q_texts))
        print(f"Loaded {len(q_texts)} distinct questions from database.")
    finally:
        db.close()

    if len(q_texts) < 10:
        print("Not enough questions in DB to analyze.")
        return

    print("Computing raw embeddings...")
    raw_embeddings = embedding_service.embed_texts(q_texts)

    stripped_texts = [strip_template_phrases(t) for t in q_texts]
    print("Computing stripped embeddings...")
    stripped_embeddings = embedding_service.embed_texts(stripped_texts)

    pairs = []
    seen_pairs = set()

    n = len(q_texts)
    for i in range(n):
        for j in range(i + 1, n):
            sim_raw = float(cosine_similarity(raw_embeddings[i], raw_embeddings[j]))
            if 0.75 <= sim_raw <= 0.90:
                sim_stripped = float(cosine_similarity(stripped_embeddings[i], stripped_embeddings[j]))
                pair_key = tuple(sorted([q_texts[i], q_texts[j]]))
                if pair_key not in seen_pairs:
                    seen_pairs.add(pair_key)
                    pairs.append({
                        "question_a": q_texts[i],
                        "question_b": q_texts[j],
                        "stripped_a": stripped_texts[i],
                        "stripped_b": stripped_texts[j],
                        "raw_similarity": round(sim_raw, 4),
                        "stripped_similarity": round(sim_stripped, 4),
                        "similarity_delta": round(sim_raw - sim_stripped, 4)
                    })

    print(f"Found {len(pairs)} candidate pairs with raw similarity between 0.75 and 0.90.")

    # Sort pairs by raw similarity descending
    pairs.sort(key=lambda x: x["raw_similarity"], reverse=True)
    selected_pairs = pairs[:40]

    output_csv = Path(__file__).resolve().parent.parent / "duplicate_pairs.csv"
    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["pair_id", "question_a", "question_b", "raw_similarity", "stripped_similarity", "delta", "is_duplicate"])
        for idx, p in enumerate(selected_pairs, start=1):
            writer.writerow([
                idx,
                p["question_a"],
                p["question_b"],
                p["raw_similarity"],
                p["stripped_similarity"],
                p["similarity_delta"],
                ""  # empty is_duplicate column as required
            ])

    print(f"Exported {len(selected_pairs)} pairs to {output_csv}")

    # Compute and report metrics
    if selected_pairs:
        raw_sims = [p["raw_similarity"] for p in selected_pairs]
        stripped_sims = [p["stripped_similarity"] for p in selected_pairs]
        deltas = [p["similarity_delta"] for p in selected_pairs]
        print("\n=== TEMPLATE PHRASE STRIPPING ANALYSIS ===")
        print(f"Pairs Analyzed: {len(selected_pairs)}")
        print(f"Raw Similarity Mean: {np.mean(raw_sims):.4f} (std: {np.std(raw_sims):.4f}, min: {np.min(raw_sims):.4f}, max: {np.max(raw_sims):.4f})")
        print(f"Stripped Similarity Mean: {np.mean(stripped_sims):.4f} (std: {np.std(stripped_sims):.4f}, min: {np.min(stripped_sims):.4f}, max: {np.max(stripped_sims):.4f})")
        print(f"Average Similarity Reduction (Delta): {np.mean(deltas):.4f} (max drop: {np.max(deltas):.4f})")
        print(f"Pairs dropping below 0.82 threshold when stripped: {sum(1 for s in stripped_sims if s < 0.82)} / {len(selected_pairs)} ({sum(1 for s in stripped_sims if s < 0.82)/len(selected_pairs)*100:.1f}%)")

if __name__ == "__main__":
    main()
