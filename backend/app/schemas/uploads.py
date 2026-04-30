from datetime import datetime
from pydantic import BaseModel


class UploadOut(BaseModel):
    id: str
    file_name: str
    file_type: str
    mime_type: str
    file_size: int
    created_at: datetime

    class Config:
        from_attributes = True
