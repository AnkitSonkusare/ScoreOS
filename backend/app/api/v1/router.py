from fastapi import APIRouter

from app.api.v1 import academic, adaptive, chat, documents, search, system

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(academic.router)
api_router.include_router(documents.router)
api_router.include_router(search.router)
api_router.include_router(chat.router)
api_router.include_router(adaptive.router)
