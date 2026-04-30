from fastapi import APIRouter, Depends

from app.adapters import get_enabled_languages
from app.core.deps import get_current_user

router = APIRouter(prefix="/languages", tags=["languages"])


@router.get("")
async def list_languages(current_user=Depends(get_current_user)):
    langs = get_enabled_languages()
    return {
        "languages": [
            {
                "code": l["code"],
                "display_name": l["display_name"],
                "direction": l["direction"],
                "is_cjk": l["is_cjk"],
            }
            for l in langs
        ]
    }
