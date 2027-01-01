from fastapi import APIRouter

from app.api.routes.health import router as health_router
from app.api.routes.metrics import router as metrics_router
from app.api.routes.reports import router as reports_router
from app.api.routes.sales import router as sales_router
from app.api.routes.sources import router as sources_router
from app.api.routes.tasks import router as tasks_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(tasks_router)
api_router.include_router(sales_router)
api_router.include_router(sources_router)
api_router.include_router(reports_router)
api_router.include_router(metrics_router)
