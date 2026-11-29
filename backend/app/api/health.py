"""
GET /health

Reports whether the app process is up AND whether the database is
reachable. Separating "process is up" from "dependencies are healthy"
matters once this is deployed: a load balancer can use this to decide
whether to route traffic here.
"""

from fastapi import APIRouter

from app.database import check_database_connection

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict:
    db_ok = check_database_connection()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "unreachable",
    }
