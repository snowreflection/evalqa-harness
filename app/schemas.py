"""Pydantic v2 request/response contracts with strict validation."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- auth ----------
class TokenRequest(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str
    user_id: int


# ---------- catalog ----------
class ProductOut(BaseModel):
    id: int
    sku: str
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    category: str
    price_cents: int
    stock: int
    is_active: int


class ProductListResponse(BaseModel):
    items: list[ProductOut]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------- orders ----------
class OrderItemOut(BaseModel):
    id: int
    product_id: int
    product_name_zh: str | None = None
    product_name_en: str | None = None
    quantity: int
    unit_price_cents: int


class OrderOut(BaseModel):
    id: int
    order_no: str
    user_id: int
    status: str
    total_cents: int
    tracking_no: str | None = None
    refund_eligible: int
    created_at: str
    updated_at: str
    items: list[OrderItemOut] = []


class OrderStatusUpdate(StrictModel):
    status: Literal["pending", "paid", "shipped", "delivered", "cancelled", "refunded"]
    reason: str | None = Field(default=None, max_length=200)


# ---------- tickets ----------
TicketCategory = Literal["refund", "delivery", "product", "account", "other"]
TicketStatus = Literal["open", "in_progress", "resolved", "closed"]


class TicketCreate(StrictModel):
    order_id: int | None = Field(default=None, ge=1)
    subject: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)
    category: TicketCategory


class TicketOut(BaseModel):
    id: int
    ticket_no: str
    user_id: int
    order_id: int | None = None
    subject: str
    description: str
    category: str
    status: str
    created_at: str
    updated_at: str


class TicketListResponse(BaseModel):
    items: list[TicketOut]
    total: int
    page: int
    page_size: int


class TicketStatusUpdate(StrictModel):
    status: TicketStatus
    note: str | None = Field(default=None, max_length=500)


class BulkStatusRequest(StrictModel):
    ticket_ids: list[int] = Field(min_length=1, max_length=100)
    status: TicketStatus


class BulkStatusResponse(BaseModel):
    updated: int
    ticket_ids: list[int]
    status: str


# ---------- ratings ----------
class RatingCreate(StrictModel):
    target_type: Literal["product", "service"]
    target_id: int = Field(ge=1)
    # Score bounds are enforced by the service layer (BUG-04 switch lives there).
    score: int
    comment: str = Field(default="", max_length=500)


class RatingOut(BaseModel):
    id: int
    user_id: int
    target_type: str
    target_id: int
    score: int
    comment: str
    created_at: str
    updated_at: str


class RatingSummary(BaseModel):
    target_type: str
    target_id: int
    count: int
    average_score: float | None
    max_score: int | None
    min_score: int | None


# ---------- QA ----------
class QaAskRequest(StrictModel):
    question: str = Field(min_length=1, max_length=1000)
    prompt_version: Literal["v1", "v2"] = "v2"
    mode: Literal["mock", "live"] = "mock"


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class QaAskResponse(BaseModel):
    answer: str
    citations: list[int]
    prompt_version: str
    mode: str
    latency_ms: float
    token_usage: TokenUsage
    model: str
    refused: bool = False
    need_clarification: bool = False


class MessageResponse(BaseModel):
    detail: str
