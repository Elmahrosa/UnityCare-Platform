from app.models.user import User, UserRole
from app.schemas.consent import (
    ConsentCreate,
    ConsentPurpose,
    ConsentResponse,
    ConsentRevoke,
)
from app.schemas.medical import (
    AppointmentCreate,
    AppointmentResponse,
    AppointmentUpdate,
    MedicalRecordCreate,
    MedicalRecordResponse,
    VitalSignsCreate,
    VitalSignsResponse,
)
from app.schemas.patient import PatientCreate, PatientResponse
from app.schemas.user import LoginRequest, TokenResponse, UserCreate, UserResponse
