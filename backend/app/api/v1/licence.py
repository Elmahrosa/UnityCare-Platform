from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.auth import require_role
from app.models.user import User, UserRole
from app.services import licensing

router = APIRouter(prefix="/licence", tags=["Licence"])


@router.get("")
async def get_licence_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.SUPER_ADMIN)),
):
    """Licence state for support. Never exposes the licence file or key itself."""
    result = await licensing.check(db)
    return licensing.status_payload(result)
