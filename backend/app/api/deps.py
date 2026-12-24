from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.core.config import Settings
from app.core.secrets import SecretStore
from app.document_processing.worker import ProcessingWorker
from app.modules.registry import ModuleRegistry
from app.rag.vector_store import QdrantLocalAdapter


@dataclass
class AppContext:
    settings: Settings
    secret_store: SecretStore
    vector_store: QdrantLocalAdapter
    worker: ProcessingWorker
    module_registry: ModuleRegistry


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx
