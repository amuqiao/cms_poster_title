from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.uploads import UploadOut
from app.services.upload_service import UploadService

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("", status_code=201, response_model=UploadOut)
async def upload_file(
    file: UploadFile = File(...),
    file_type: str = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    data = await file.read()
    upload = await UploadService.upload(
        db,
        user=current_user,
        file_data=data,
        original_filename=file.filename or "upload",
        file_type=file_type,
    )
    return UploadOut(
        id=str(upload.id),
        file_name=upload.file_name,
        file_type=upload.file_type,
        mime_type=upload.mime_type,
        file_size=upload.file_size,
        created_at=upload.created_at,
    )
