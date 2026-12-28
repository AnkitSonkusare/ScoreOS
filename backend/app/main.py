from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import AppContext
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging_config import configure_logging
from app.core.secrets import SecretStore
from app.core.security import LocalOriginGuard
from app.database.base import Base
from app.database.fts import ensure_fts_table
from app.database.session import (
    close_db_engine,
    get_session_factory,
    init_db_engine,
)
from app.document_processing.worker import ProcessingWorker
import app.models  # noqa: F401
from app.modules.registry import build_default_registry
from app.rag.vector_store import close_vector_store, init_vector_store
from app.services.chat_service import cleanup_empty_conversations, ensure_local_embedding_provider
from app.services.settings_service import ensure_defaults

logger = logging.getLogger(__name__)


def _run_migrations_or_bootstrap(settings: Settings) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_ini = backend_dir / "alembic.ini"
    try:
        if alembic_ini.exists():
            cfg = AlembicConfig(str(alembic_ini))
            cfg.set_main_option("script_location", str(backend_dir / "alembic"))
            cfg.set_main_option("sqlalchemy.url", settings.database_url)
            cfg.attributes["sqlalchemy_url"] = settings.database_url
            command.upgrade(cfg, "head")
            return
    except Exception as exc:
        logger.warning("Alembic migration fell back to metadata bootstrap: %s", exc)
    engine = init_db_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)


def create_app(
    settings_override: Settings | None = None,
    *,
    use_keyring: bool = True,
) -> FastAPI:
    settings = settings_override or get_settings()
    settings.ensure_directories()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _run_migrations_or_bootstrap(settings)
        init_db_engine(settings.database_url)
        factory = get_session_factory()

        registry = build_default_registry()
        with factory() as db:
            ensure_fts_table(db)
            ensure_defaults(db)
            registry.seed_defaults(db)
            if settings.auto_seed_local_embeddings:
                ensure_local_embedding_provider(db)
            removed_empty = cleanup_empty_conversations(db, older_than_minutes=30)
            if removed_empty:
                logger.info("Cleaned up %d stale empty conversation(s).", removed_empty)

        secret_store = SecretStore(settings.config_dir / "secret.key", use_keyring=use_keyring)
        vector_store = init_vector_store(settings.qdrant_dir)
        worker = ProcessingWorker(settings, vector_store, secret_store)

        # Non-blocking warm-up of cached local E5-small embeddings (eliminates ~1.3s cold first query)
        def _warm_local_embedder() -> None:
            try:
                from app.models.chat import AIProviderConfig
                from app.rag.embeddings.local_embedder import (
                    DEFAULT_LOCAL_EMBEDDING_MODEL,
                    embed_texts_local,
                    is_fastembed_model_cached,
                )

                cache_dir = settings.indexes_dir / "models" / "fastembed"
                with factory() as wdb:
                    emb_p = (
                        wdb.query(AIProviderConfig)
                        .filter(
                            AIProviderConfig.is_default_embedding.is_(True),
                            AIProviderConfig.is_enabled.is_(True),
                            AIProviderConfig.provider_type == "local_fastembed",
                        )
                        .first()
                    )
                if emb_p and is_fastembed_model_cached(
                    cache_dir, emb_p.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL
                ):
                    embed_texts_local(
                        ["warmup"],
                        model=emb_p.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                        cache_dir=cache_dir,
                        input_type="query",
                    )
                    logger.info("Local embedding model warmed up and ready (~4ms queries).")
            except Exception as exc:
                logger.debug("Local embedding warm-up skipped: %s", exc)

        import threading

        threading.Thread(target=_warm_local_embedder, name="scoreos-emb-warmup", daemon=True).start()
        await worker.start()

        app.state.ctx = AppContext(
            settings=settings,
            secret_store=secret_store,
            vector_store=vector_store,
            worker=worker,
            module_registry=registry,
        )
        logger.info("ScoreOS backend ready at http://%s:%s (data=%s)", settings.host, settings.port, settings.data_dir)
        try:
            yield
        finally:
            await worker.stop()
            close_vector_store()
            close_db_engine()
            logger.info("ScoreOS backend shut down cleanly.")

    app = FastAPI(
        title="ScoreOS API",
        description="Local-First Academic Operating System Backend (Phase 0 & Phase 1)",
        version=settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept"],
    )
    app.add_middleware(
        LocalOriginGuard,
        allowed_hosts=settings.allowed_host_list,
        allowed_origins=settings.cors_origin_list,
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")

    # Optional single-server mode: serve built frontend/dist cleanly when present (Docker / self-host)
    if settings.serve_frontend:
        dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        if (dist_dir / "index.html").is_file():
            from fastapi import Request
            from fastapi.responses import FileResponse
            from fastapi.staticfiles import StaticFiles

            assets_dir = dist_dir / "assets"
            if assets_dir.is_dir():
                app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")
            brand_dir = dist_dir / "brand"
            if brand_dir.is_dir():
                app.mount("/brand", StaticFiles(directory=str(brand_dir)), name="frontend-brand")

            resolved_dist = dist_dir.resolve()
            index_html = resolved_dist / "index.html"

            @app.middleware("http")
            async def spa_fallback_middleware(request: Request, call_next):
                response = await call_next(request)
                if (
                    response.status_code == 404
                    and request.method in ("GET", "HEAD")
                    and not request.url.path.startswith("/api/")
                    and not request.url.path.startswith("/docs")
                    and not request.url.path.startswith("/openapi.json")
                ):
                    rel = request.url.path.lstrip("/")
                    if rel:
                        candidate = (resolved_dist / rel).resolve()
                        if resolved_dist in candidate.parents and candidate.is_file():
                            return FileResponse(candidate)
                    return FileResponse(index_html)
                return response

    return app


app = create_app()
