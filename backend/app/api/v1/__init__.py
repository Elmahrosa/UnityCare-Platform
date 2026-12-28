from app.api.v1.admin import router as admin_router
from app.api.v1.audit import router as audit_router
from app.api.v1.auth import router as auth_router
from app.api.v1.consents import router as consents_router
from app.api.v1.demo import router as demo_router
from app.api.v1.licence import router as licence_router
from app.api.v1.medical import router as medical_router
from app.api.v1.patients import router as patients_router
from app.api.v1.research import router as research_router
from app.api.v1.telemedicine import router as telemedicine_router

__all__ = ["admin_router", "audit_router", "auth_router", "consents_router", "demo_router", "licence_router", "medical_router", "patients_router", "research_router", "telemedicine_router"]
