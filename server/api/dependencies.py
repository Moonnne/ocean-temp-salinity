"""Shared FastAPI dependency declarations."""

from typing import Annotated

from fastapi import Depends, HTTPException

from server.config import ConfigError, Settings, get_settings

def load_settings() -> Settings:
    try:
        return get_settings()
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


AppSettings = Annotated[Settings, Depends(load_settings)]
