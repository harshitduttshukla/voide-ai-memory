"""Pydantic API request/response models."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class StartRecordingRequest(BaseModel):
    mic: Optional[bool] = None
    system: Optional[bool] = None


class PrivateModeRequest(BaseModel):
    enabled: bool


class AskMemoryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class GenerateSummaryRequest(BaseModel):
    force: bool = True


class SettingsUpdateRequest(BaseModel):
    updates: dict[str, Any]
