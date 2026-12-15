"""Read the validated startup snapshot; HTTP probes never repair configuration."""

from typing import Annotated

from fastapi import Depends, Request

from server.config import Settings


def load_settings(request: Request) -> Settings:
    return request.app.state.settings


AppSettings = Annotated[Settings, Depends(load_settings)]
