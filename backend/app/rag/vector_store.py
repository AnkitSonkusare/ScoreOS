from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class QdrantLocalAdapter:
    """Thread-safe local Qdrant vector store keyed dynamically by embedding dimension."""

    def __init__(self, storage_path: Path) -> None:
        self._storage_path = storage_path
        self._client: Any = None
        self._lock = threading.Lock()
        self._available = False
        self._last_error: str | None = None

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def status(self) -> str:
        if self._available:
            return "ready"
        return f"unavailable ({self._last_error})" if self._last_error else "not_initialized"

    def initialize(self) -> None:
        with self._lock:
            if self._client is not None:
                return
            try:
                from qdrant_client import QdrantClient

                self._storage_path.mkdir(parents=True, exist_ok=True)
                self._client = QdrantClient(path=str(self._storage_path))
                self._available = True
                self._last_error = None
                logger.info("Qdrant Local initialized at %s", self._storage_path)
            except Exception as exc:
                self._client = None
                self._available = False
                self._last_error = str(exc)
                logger.warning("Qdrant Local unavailable: %s", exc)

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception as exc:
                    logger.debug("Error closing Qdrant client: %s", exc)
                finally:
                    self._client = None
                    self._available = False

    def _collection_name(self, dimension: int) -> str:
        return f"scoreos_chunks_d{dimension}"

    def _ensure_collection(self, dimension: int) -> str:
        from qdrant_client.models import Distance, VectorParams

        name = self._collection_name(dimension)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing:
            self._client.create_collection(
                collection_name=name,
                vectors_config=VectorParams(size=dimension, distance=Distance.COSINE),
            )
        return name

    def list_chunk_collections(self) -> list[str]:
        if not self._available or self._client is None:
            return []
        with self._lock:
            try:
                return [
                    c.name
                    for c in self._client.get_collections().collections
                    if c.name.startswith("scoreos_chunks_d")
                ]
            except Exception:
                return []

    def upsert_chunks(
        self,
        *,
        dimension: int,
        points: list[dict[str, Any]],
    ) -> int:
        """Idempotently upserts chunk vectors keyed by chunk_id."""
        if not points:
            return 0
        if not self._available:
            self.initialize()
        if not self._available or self._client is None:
            return 0

        from qdrant_client.models import PointStruct

        with self._lock:
            collection = self._ensure_collection(dimension)
            structs = [
                PointStruct(
                    id=str(pt["id"]),
                    vector=pt["vector"],
                    payload=pt["payload"],
                )
                for pt in points
            ]
            self._client.upsert(collection_name=collection, points=structs, wait=True)
            return len(structs)

    def delete_document_points(self, document_id: str) -> None:
        if not self._available or self._client is None:
            return
        from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue

        with self._lock:
            collections = [
                c.name
                for c in self._client.get_collections().collections
                if c.name.startswith("scoreos_chunks_d")
            ]
            flt = Filter(
                must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]
            )
            for col in collections:
                try:
                    self._client.delete(
                        collection_name=col,
                        points_selector=FilterSelector(filter=flt),
                        wait=True,
                    )
                except Exception as exc:
                    logger.debug("Qdrant delete skipped in %s: %s", col, exc)

    def reset_collection(self) -> None:
        """Deletes all ScoreOS chunk collections cleanly under the adapter lock."""
        if not self._available or self._client is None:
            return
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if col.name.startswith("scoreos_chunks_d"):
                    try:
                        self._client.delete_collection(col.name)
                    except Exception as exc:
                        logger.debug("Qdrant collection delete skipped for %s: %s", col.name, exc)

    def update_document_payload(self, document_id: str, payload_patch: dict[str, Any]) -> None:
        """Synchronizes metadata (subject/unit/topic/category/filename) to Qdrant payloads."""
        if not self._available or self._client is None or not payload_patch:
            return
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        flt = Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))])
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if not col.name.startswith("scoreos_chunks_d"):
                    continue
                try:
                    self._client.set_payload(
                        collection_name=col.name,
                        payload=payload_patch,
                        points=flt,
                        wait=True,
                    )
                except Exception as exc:
                    logger.debug("Qdrant set_payload skipped in %s: %s", col.name, exc)

    def clear_filter_field(self, field_name: str, field_value: str) -> None:
        """Sets ``field_name`` to None across matching Qdrant points when a Subject/Unit/Topic is deleted."""
        if not self._available or self._client is None:
            return
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        flt = Filter(must=[FieldCondition(key=field_name, match=MatchValue(value=field_value))])
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if col.name.startswith("scoreos_chunks_d"):
                    try:
                        self._client.set_payload(
                            collection_name=col.name,
                            payload={field_name: None},
                            points=flt,
                            wait=True,
                        )
                    except Exception as exc:
                        logger.debug("Qdrant clear_filter_field skipped in %s: %s", col.name, exc)

    # ---- Dedicated PYQ question embedding collection (isolated from notes chunks!) ----

    def _pyq_collection_name(self, dimension: int) -> str:
        return f"scoreos_pyq_d{dimension}"

    def _ensure_pyq_collection(self, dimension: int) -> str:
        from qdrant_client.models import Distance, VectorParams

        name = self._pyq_collection_name(dimension)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing:
            self._client.create_collection(
                collection_name=name,
                vectors_config=VectorParams(size=dimension, distance=Distance.COSINE),
            )
        return name

    def upsert_pyq_points(self, *, dimension: int, points: list[dict[str, Any]]) -> int:
        if not points:
            return 0
        if not self._available:
            self.initialize()
        if not self._available or self._client is None:
            return 0
        from qdrant_client.models import PointStruct

        with self._lock:
            col = self._ensure_pyq_collection(dimension)
            structs = [
                PointStruct(id=str(pt["id"]), vector=pt["vector"], payload=pt["payload"])
                for pt in points
            ]
            self._client.upsert(collection_name=col, points=structs, wait=True)
            return len(structs)

    def delete_paper_pyq_points(self, paper_id: str) -> None:
        if not self._available or self._client is None:
            return
        from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue

        flt = Filter(must=[FieldCondition(key="paper_id", match=MatchValue(value=paper_id))])
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if col.name.startswith("scoreos_pyq_d"):
                    try:
                        self._client.delete(
                            collection_name=col.name,
                            points_selector=FilterSelector(filter=flt),
                            wait=True,
                        )
                    except Exception as exc:
                        logger.debug("Qdrant PYQ paper delete skipped in %s: %s", col.name, exc)

    def delete_pyq_point(self, question_id: str) -> None:
        if not self._available or self._client is None:
            return
        from qdrant_client.models import PointIdsList

        with self._lock:
            for col in list(self._client.get_collections().collections):
                if col.name.startswith("scoreos_pyq_d"):
                    try:
                        self._client.delete(
                            collection_name=col.name,
                            points_selector=PointIdsList(points=[str(question_id)]),
                            wait=True,
                        )
                    except Exception as exc:
                        logger.debug("Qdrant PYQ point delete skipped in %s: %s", col.name, exc)

    def reset_pyq_collections(self) -> None:
        if not self._available or self._client is None:
            return
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if col.name.startswith("scoreos_pyq_d"):
                    try:
                        self._client.delete_collection(col.name)
                    except Exception as exc:
                        logger.debug("Qdrant PYQ collection delete skipped for %s: %s", col.name, exc)

    def fetch_subject_pyq_vectors(
        self,
        *,
        subject_id: str,
        embedding_model: str | None = None,
    ) -> tuple[dict[str, list[float]], str | None]:
        """Fetches stored PYQ vectors for a subject from Qdrant (no re-embedding needed)."""
        if not self._available:
            self.initialize()
        if not self._available or self._client is None:
            return {}, embedding_model
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        must: list[Any] = [FieldCondition(key="subject_id", match=MatchValue(value=subject_id))]
        if embedding_model:
            must.append(FieldCondition(key="embedding_model", match=MatchValue(value=embedding_model)))
        qf = Filter(must=must)

        vec_map: dict[str, list[float]] = {}
        found_model = embedding_model
        with self._lock:
            for col in list(self._client.get_collections().collections):
                if not col.name.startswith("scoreos_pyq_d"):
                    continue
                offset = None
                while True:
                    points, next_offset = self._client.scroll(
                        collection_name=col.name,
                        scroll_filter=qf,
                        limit=256,
                        offset=offset,
                        with_payload=True,
                        with_vectors=True,
                    )
                    for pt in points or []:
                        vec = pt.vector
                        if isinstance(vec, list) and vec:
                            vec_map[str(pt.id)] = [float(x) for x in vec]
                            if not found_model and isinstance(pt.payload, dict):
                                pm = pt.payload.get("embedding_model")
                                if pm:
                                    found_model = str(pm)
                    if next_offset is None:
                        break
                    offset = next_offset
        return vec_map, found_model

    def search_pyq(
        self,
        *,
        query_vector: list[float],
        limit: int = 5,
        subject_id: str | None = None,
        unit_id: str | None = None,
        embedding_model: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._available or self._client is None or not query_vector:
            return []
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        col_name = self._pyq_collection_name(len(query_vector))
        with self._lock:
            existing = {c.name for c in self._client.get_collections().collections}
            if col_name not in existing:
                return []
            must: list[Any] = []
            if subject_id:
                must.append(FieldCondition(key="subject_id", match=MatchValue(value=subject_id)))
            if unit_id:
                must.append(FieldCondition(key="unit_id", match=MatchValue(value=unit_id)))
            if embedding_model:
                must.append(FieldCondition(key="embedding_model", match=MatchValue(value=embedding_model)))
            qf = Filter(must=must) if must else None
            if hasattr(self._client, "query_points"):
                resp = self._client.query_points(
                    collection_name=col_name,
                    query=query_vector,
                    query_filter=qf,
                    limit=limit,
                    with_payload=True,
                )
                hits = resp.points or []
            else:
                hits = self._client.search(
                    collection_name=col_name,
                    query_vector=query_vector,
                    query_filter=qf,
                    limit=limit,
                    with_payload=True,
                )
            return [
                {"question_id": str(hit.id), "score": float(hit.score), "payload": dict(hit.payload or {})}
                for hit in hits
            ]

    def search(
        self,
        *,
        query_vector: list[float],
        limit: int = 12,
        subject_id: str | None = None,
        unit_id: str | None = None,
        topic_id: str | None = None,
        category: str | None = None,
        file_ext: str | None = None,
        embedding_model: str | None = None,
        document_ids: list[str] | None = None,
        exclude_document_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if not self._available or self._client is None or not query_vector:
            return []
        from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

        col_name = self._collection_name(len(query_vector))
        with self._lock:
            existing = {c.name for c in self._client.get_collections().collections}
            if col_name not in existing:
                return []

            must: list[Any] = []
            must_not: list[Any] = []
            if subject_id:
                must.append(FieldCondition(key="subject_id", match=MatchValue(value=subject_id)))
            if unit_id:
                must.append(FieldCondition(key="unit_id", match=MatchValue(value=unit_id)))
            if topic_id:
                must.append(FieldCondition(key="topic_id", match=MatchValue(value=topic_id)))
            if category:
                must.append(FieldCondition(key="category", match=MatchValue(value=category)))
            if file_ext:
                must.append(FieldCondition(key="file_ext", match=MatchValue(value=file_ext)))
            if embedding_model:
                must.append(
                    FieldCondition(key="embedding_model", match=MatchValue(value=embedding_model))
                )
            if document_ids:
                must.append(FieldCondition(key="document_id", match=MatchAny(any=list(document_ids))))
            if exclude_document_ids:
                must_not.append(
                    FieldCondition(key="document_id", match=MatchAny(any=list(exclude_document_ids)))
                )

            query_filter = Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None

            # Support both newer query_points() and legacy search() APIs cleanly
            if hasattr(self._client, "query_points"):
                resp = self._client.query_points(
                    collection_name=col_name,
                    query=query_vector,
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )
                hits = resp.points or []
            else:
                hits = self._client.search(
                    collection_name=col_name,
                    query_vector=query_vector,
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )
            return [
                {
                    "chunk_id": str(hit.id),
                    "score": float(hit.score),
                    "payload": dict(hit.payload or {}),
                }
                for hit in hits
            ]


_vector_store: QdrantLocalAdapter | None = None


def init_vector_store(storage_path: Path) -> QdrantLocalAdapter:
    global _vector_store
    if _vector_store is not None:
        _vector_store.close()
    _vector_store = QdrantLocalAdapter(storage_path)
    _vector_store.initialize()
    return _vector_store


def get_vector_store() -> QdrantLocalAdapter:
    if _vector_store is None:
        from app.core.config import get_settings

        return init_vector_store(get_settings().qdrant_dir)
    return _vector_store


def close_vector_store() -> None:
    global _vector_store
    if _vector_store is not None:
        _vector_store.close()
        _vector_store = None
