"""Shared JSON contract for business endpoints."""

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: int
    message: str
    data: T


def success(data: T) -> ApiResponse[T]:
    return ApiResponse(code=0, message="Success", data=data)


def errors(*statuses: int) -> dict:
    return {status: {"model": ApiResponse[None]} for status in statuses}
