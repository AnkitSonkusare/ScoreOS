"""Lightweight academic RAG evaluation suite for ScoreOS.

Measures Recall@5, Mean Reciprocal Rank (MRR), and negative-query rejection rate
against realistic study notes (definitions, math formulas, tables, Hinglish, and
unanswerable off-topic queries).

Run with:
    backend\\.venv\\Scripts\\python.exe -m pytest backend\\tests\\eval_rag.py -v -s
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.core.secrets import SecretStore
from app.database.base import Base
from app.database.fts import ensure_fts_table
from app.database.session import close_db_engine, get_session_factory, init_db_engine
from app.document_processing.chunking.semantic_chunker import chunk_pages
from app.document_processing.indexing.indexer import embed_document_chunks, replace_extracted_content
from app.document_processing.parsers.base import ParsedDocument, ParsedPage
from app.models.academic import Subject
from app.models.chat import AIProviderConfig
from app.models.document import Document
from app.rag.embeddings.local_embedder import DEFAULT_LOCAL_EMBEDDING_MODEL, is_fastembed_model_cached
from app.rag.retrievers.hybrid import hybrid_retrieve
from app.rag.vector_store import QdrantLocalAdapter


_CORPUS_PAGES = [
    ParsedPage(
        page_number=1,
        section_title="Sum Rule and Disjoint Counting",
        extraction_method="vision",
        text_content=(
            "## Sum Rule\n\n"
            "If event A can occur in $m$ ways and event B can occur in $n$ ways, and A and B are disjoint "
            "(cannot occur simultaneously), then A or B can occur in $m + n$ ways.\n\n"
            "Set-theoretic form: $|A \\cup B| = |A| + |B|$ when $A \\cap B = \\emptyset$."
        ),
    ),
    ParsedPage(
        page_number=2,
        section_title="Product Rule",
        extraction_method="vision",
        text_content=(
            "## Product Rule\n\n"
            "If a procedure breaks down into two sequential tasks where Task 1 has $m$ ways and Task 2 has $n$ ways "
            "independent of Task 1, there are $m \\times n$ total ways.\n\n"
            "Example: Going from city X to Y has 4 roads and Y to Z has 5 roads, so $4 \\times 5 = 20$ routes."
        ),
    ),
    ParsedPage(
        page_number=3,
        section_title="Pigeonhole Principle",
        extraction_method="vision",
        text_content=(
            "## Pigeonhole Principle\n\n"
            "If $k+1$ or more objects are placed into $k$ boxes, then at least one box contains two or more objects. "
            "Generalized form: at least one box holds $\\lceil N / k \\rceil$ objects."
        ),
    ),
    ParsedPage(
        page_number=4,
        section_title="Sorting Algorithms Complexity Table",
        extraction_method="vision",
        text_content=(
            "## Sorting Complexity\n\n"
            "| Algorithm | Best | Average | Worst |\n"
            "| --- | --- | --- | --- |\n"
            "| Merge Sort | O(n log n) | O(n log n) | O(n log n) |\n"
            "| Quick Sort | O(n log n) | O(n log n) | O(n^2) |"
        ),
    ),
]

_EVAL_CASES = [
    ("What is the sum rule when two sets are disjoint?", 1, True),
    ("|A ∪ B| = |A| + |B|", 1, True),
    ("sum rule kya hai hinglish mein batao", 1, True),
    ("How many routes from city X to Y to Z using product rule?", 2, True),
    ("If k+1 objects go into k boxes what happens?", 3, True),
    ("What is the worst case time complexity of Quick Sort?", 4, True),
    ("Explain the recipe for baking chocolate cake", None, False),
]


def test_rag_eval_benchmark() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        settings = Settings(data_dir=tmp, auto_seed_local_embeddings=False)
        settings.ensure_directories()
        engine = init_db_engine(settings.database_url)
        Base.metadata.create_all(bind=engine)
        vs = QdrantLocalAdapter(settings.qdrant_dir)
        vs.initialize()
        ss = SecretStore(settings.config_dir / "secret.key", use_keyring=False)
        factory = get_session_factory()

        try:
            with factory() as db:
                ensure_fts_table(db)
                sub = Subject(name="Discrete Math & DSA")
                db.add(sub)
                db.flush()
                doc = Document(
                    subject_id=sub.id,
                    original_filename="eval_notes.pdf",
                    stored_path="uploads/eval_notes.pdf",
                    mime_type="application/pdf",
                    file_ext="pdf",
                    file_size=1024,
                    sha256_hash="evalhash",
                    category="lecture_notes",
                    status="completed",
                )
                db.add(doc)
                db.flush()

                parsed = ParsedDocument(pages=_CORPUS_PAGES, ocr_used=True, ocr_engine="vision:test")
                chunks = chunk_pages(_CORPUS_PAGES)
                replace_extracted_content(db, doc, parsed, chunks, vector_store=vs)

                cache_dir = Path(__file__).resolve().parents[2] / "data" / "indexes" / "models" / "fastembed"
                if is_fastembed_model_cached(cache_dir):
                    db.add(
                        AIProviderConfig(
                            name="Local E5",
                            provider_type="local_fastembed",
                            base_url="local://fastembed",
                            embedding_model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                            is_default_embedding=True,
                            is_local=True,
                        )
                    )
                    db.commit()
                    asyncio.run(
                        embed_document_chunks(
                            db,
                            doc,
                            vector_store=vs,
                            secret_store=ss,
                            fastembed_cache_dir=cache_dir,
                            allow_local_fallback=True,
                        )
                    )

                pos_hits = 0
                pos_total = 0
                rr_sum = 0.0
                neg_rejected = 0
                neg_total = 0

                for query, expected_page, should_match in _EVAL_CASES:
                    results, info = asyncio.run(
                        hybrid_retrieve(
                            db,
                            vector_store=vs,
                            secret_store=ss,
                            query=query,
                            mode="hybrid",
                            top_k=5,
                            fastembed_cache_dir=cache_dir,
                            min_relevance_score=0.25,
                        )
                    )
                    if should_match:
                        pos_total += 1
                        pages_returned = [r.page_number for r in results]
                        if expected_page in pages_returned:
                            pos_hits += 1
                            rank = pages_returned.index(expected_page) + 1
                            rr_sum += 1.0 / rank
                    else:
                        neg_total += 1
                        if info.low_confidence or not results:
                            neg_rejected += 1

                recall_at_5 = pos_hits / max(1, pos_total)
                mrr = rr_sum / max(1, pos_total)
                neg_rate = neg_rejected / max(1, neg_total)
                print(f"\nRAG Eval -> Recall@5={recall_at_5:.2f} | MRR={mrr:.2f} | NegReject={neg_rate:.2f}")
                assert recall_at_5 >= 0.83
                assert mrr >= 0.70
                assert neg_rate >= 1.0
        finally:
            vs.close()
            close_db_engine()
