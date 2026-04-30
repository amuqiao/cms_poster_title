from fastapi import APIRouter, Depends

from app.adapters.ai import registry
from app.core.deps import get_current_user

router = APIRouter(prefix="/models", tags=["models"])


@router.get("")
async def list_models(current_user=Depends(get_current_user)):
    return {
        "models": [
            {
                "id": m.id,
                "vendor": m.vendor,
                "display_name": m.display_name,
                "supports_edit": m.supports_edit,
                "params": m.params,
            }
            for m in registry.list_image_models()
        ]
    }
