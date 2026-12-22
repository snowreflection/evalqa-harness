"""FastAPI application entry point for the EvalQA Harness demo customer-service system."""
from __future__ import annotations

import secrets
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import APP_VERSION, get_db_path, is_bug_active, load_local_env
from .db import connect, init_db
from .schemas import (
    BulkStatusRequest,
    BulkStatusResponse,
    OrderOut,
    OrderStatusUpdate,
    ProductListResponse,
    ProductOut,
    QaAskRequest,
    QaAskResponse,
    RatingCreate,
    RatingOut,
    RatingSummary,
    TicketCreate,
    TicketListResponse,
    TicketOut,
    TicketStatusUpdate,
    TokenRequest,
    TokenResponse,
)
from .services import catalog, orders, qa_engine, ratings, tickets

STATIC_DIR = Path(__file__).resolve().parent / "static"

load_local_env()


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_current_user(
    authorization: str | None = Header(default=None),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Validate Bearer token and return the current user."""
    if not authorization:
        raise HTTPException(status_code=401, detail="缺少 Authorization Bearer Token", headers={"WWW-Authenticate": "Bearer"})
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Authorization 头格式必须为 Bearer <token>", headers={"WWW-Authenticate": "Bearer"})
    row = conn.execute(
        """SELECT u.id AS user_id, u.username, u.role, u.display_name
           FROM auth_tokens t JOIN users u ON u.id = t.user_id
           WHERE t.token = ?""",
        (parts[1].strip(),),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="无效或过期的访问令牌", headers={"WWW-Authenticate": "Bearer"})
    return dict(row)


def _validate_page(page: int, page_size: int) -> None:
    if page < 1:
        raise HTTPException(status_code=422, detail="page must be >= 1")
    if page_size < 1 or page_size > 50:
        raise HTTPException(status_code=422, detail="page_size must be between 1 and 50")


def _get_token_user(conn: sqlite3.Connection, username: str, password: str) -> sqlite3.Row | None:
    from .db import hash_password

    return conn.execute(
        "SELECT * FROM users WHERE username = ? AND password_hash = ?",
        (username, hash_password(password)),
    ).fetchone()


def create_app(db_path: str | Path | None = None) -> FastAPI:
    path = Path(db_path) if db_path is not None else get_db_path()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(app.state.db_path)
        yield

    app = FastAPI(
        title="EvalQA Harness Demo Customer Service",
        description="Bilingual customer-service + knowledge-base QA system under test (EvalQA Harness).",
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.state.db_path = str(path)

    # ---------------- health ----------------
    @app.get("/health")
    def health(conn: sqlite3.Connection = Depends(get_db)) -> dict:
        try:
            conn.execute("SELECT 1").fetchone()
        except Exception as exc:  # pragma: no cover
            raise HTTPException(status_code=503, detail=f"database unavailable: {exc}")
        return {"status": "ok", "database": "ok", "service": "evalqa-harness", "version": __version__}

    # ---------------- auth ----------------
    @app.post("/api/auth/token", response_model=TokenResponse)
    def issue_token(payload: TokenRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
        user = _get_token_user(conn, payload.username, payload.password)
        if user is None:
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO auth_tokens (token, user_id) VALUES (?, ?)", (token, user["id"]))
        conn.commit()
        return {"access_token": token, "token_type": "bearer", "role": user["role"], "username": user["username"], "user_id": user["id"]}

    # ---------------- products ----------------
    @app.get("/api/products", response_model=ProductListResponse)
    def list_products(
        request: Request,
        q: str | None = Query(default=None, max_length=100),
        category: str | None = Query(default=None, max_length=50),
        page: int = Query(default=1),
        page_size: int = Query(default=20),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        try:
            data = catalog.search_products(
                conn, q=q, category=category, page=page, page_size=page_size,
                page_size_given=("page_size" in request.query_params),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return data

    @app.get("/api/products/{product_id}", response_model=ProductOut)
    def get_product(product_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
        item = catalog.get_product(conn, product_id)
        if item is None:
            raise HTTPException(status_code=404, detail="商品不存在")
        return item

    @app.get("/api/categories")
    def list_categories(conn: sqlite3.Connection = Depends(get_db)) -> dict:
        rows = conn.execute("SELECT category, COUNT(*) AS c FROM products GROUP BY category ORDER BY category").fetchall()
        return {"categories": [{"name": r["category"], "count": r["c"]} for r in rows]}

    # ---------------- orders ----------------
    @app.get("/api/orders/{order_id}", response_model=OrderOut)
    def get_order(order_id: int, user: dict = Depends(get_current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
        order = orders.get_order(conn, order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="订单不存在")
        if user["role"] == "customer" and order["user_id"] != user["user_id"]:
            raise HTTPException(status_code=403, detail="无权查看他人的订单")
        return order

    @app.patch("/api/orders/{order_id}/status", response_model=OrderOut)
    def patch_order_status(
        order_id: int,
        payload: OrderStatusUpdate,
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        order = orders.get_order(conn, order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="订单不存在")
        if user["role"] == "customer" and order["user_id"] != user["user_id"]:
            raise HTTPException(status_code=403, detail="无权修改他人的订单")
        ok, detail = orders.update_order_status(conn, order_id, payload.status)
        if not ok:
            if detail == "not_found":
                raise HTTPException(status_code=404, detail="订单不存在")
            raise HTTPException(status_code=409, detail=f"非法状态流转：{detail}")
        conn.commit()
        return orders.get_order(conn, order_id)

    # ---------------- tickets ----------------
    @app.post("/api/tickets", response_model=TicketOut, status_code=201)
    def create_ticket_endpoint(
        payload: TicketCreate,
        response: Response,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        if payload.order_id is not None:
            exists = conn.execute("SELECT 1 FROM orders WHERE id = ?", (payload.order_id,)).fetchone()
            if exists is None:
                raise HTTPException(status_code=404, detail="关联订单不存在")
        try:
            ticket, replayed = tickets.create_ticket(
                conn, user["user_id"], payload.subject, payload.description,
                payload.category, payload.order_id, idempotency_key,
            )
        except PermissionError:
            raise HTTPException(status_code=409, detail="Idempotency-Key 已被其他用户使用")
        if replayed:
            response.status_code = 200
            response.headers["X-Idempotent-Replay"] = "true"
        return ticket

    @app.get("/api/tickets", response_model=TicketListResponse)
    def list_tickets_endpoint(
        status: str | None = Query(default=None),
        category: str | None = Query(default=None),
        page: int = Query(default=1),
        page_size: int = Query(default=20),
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        _validate_page(page, page_size)
        if status is not None and status not in tickets.TICKET_STATUSES:
            raise HTTPException(status_code=422, detail="invalid status filter")
        return tickets.list_tickets(conn, user["user_id"], user["role"], status, category, page, page_size)

    @app.get("/api/tickets/{ticket_id}", response_model=TicketOut)
    def get_ticket_endpoint(ticket_id: int, user: dict = Depends(get_current_user), conn: sqlite3.Connection = Depends(get_db)) -> dict:
        ticket = tickets.get_ticket(conn, ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="工单不存在")
        if user["role"] == "customer" and ticket["user_id"] != user["user_id"]:
            raise HTTPException(status_code=403, detail="无权查看他人的工单")
        return ticket

    @app.patch("/api/tickets/{ticket_id}", response_model=TicketOut)
    def update_ticket_endpoint(
        ticket_id: int,
        payload: TicketStatusUpdate,
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        ticket = tickets.get_ticket(conn, ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="工单不存在")
        # BUG-08: missing role check lets a customer update any ticket.
        if not is_bug_active("BUG-08") and user["role"] not in ("agent", "admin"):
            raise HTTPException(status_code=403, detail="只有客服或管理员可以更新工单")
        ok, detail = tickets.update_ticket_status(conn, ticket_id, payload.status)
        if not ok:
            if detail == "not_found":
                raise HTTPException(status_code=404, detail="工单不存在")
            raise HTTPException(status_code=409, detail=f"非法工单状态流转：{detail}")
        return tickets.get_ticket(conn, ticket_id)

    @app.post("/api/admin/tickets/bulk-status", response_model=BulkStatusResponse)
    def bulk_ticket_status(
        payload: BulkStatusRequest,
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")
        try:
            updated = tickets.bulk_update_status(conn, payload.ticket_ids, payload.status)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        return {"updated": updated, "ticket_ids": payload.ticket_ids, "status": payload.status}

    # ---------------- ratings ----------------
    @app.post("/api/ratings", response_model=RatingOut)
    def create_rating(
        payload: RatingCreate,
        response: Response,
        user: dict = Depends(get_current_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        if payload.target_type == "product":
            exists = conn.execute("SELECT 1 FROM products WHERE id = ?", (payload.target_id,)).fetchone()
            if exists is None:
                raise HTTPException(status_code=404, detail="评分对象不存在")
        try:
            row, created = ratings.upsert_rating(conn, user["user_id"], payload.target_type, payload.target_id, payload.score, payload.comment)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        response.status_code = 201 if created else 200
        return row

    @app.get("/api/ratings")
    def list_ratings_endpoint(target_type: str | None = None, target_id: int | None = None, conn: sqlite3.Connection = Depends(get_db)) -> dict:
        return {"items": ratings.list_ratings(conn, target_type, target_id)}

    @app.get("/api/ratings/summary", response_model=RatingSummary)
    def rating_summary_endpoint(target_type: str, target_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
        return ratings.rating_summary(conn, target_type, target_id)

    # ---------------- QA ----------------
    @app.post("/api/qa/ask", response_model=QaAskResponse)
    def qa_ask(payload: QaAskRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
        try:
            return qa_engine.ask(conn, payload.question, payload.prompt_version, payload.mode)
        except qa_engine.LLMNotConfiguredError:
            raise HTTPException(status_code=503, detail="DEEPSEEK_API_KEY 未配置，无法使用 live 模式；请使用 mock 模式")
        except qa_engine.LLMTimeoutError:
            # BUG-10: uncaught upstream timeout becomes a bare 500.
            if is_bug_active("BUG-10"):
                raise
            raise HTTPException(status_code=504, detail="上游 LLM 请求超时，请稍后重试")
        except qa_engine.LLMUpstreamError:
            raise HTTPException(status_code=502, detail="上游 LLM 服务异常，请稍后重试")

    # ---------------- static demo UI ----------------
    if (STATIC_DIR / "index.html").exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        def index_page() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
