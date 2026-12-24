from __future__ import annotations

import csv
import io
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, update, func, and_
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as DBSession

from .db import Base, engine, SessionLocal, get_db
from .models import (
    User, Session as LoginSession, LoginAttempt, RateLimitBucket, RepairEvent,
    EventMembership, StaffInvite, RepairTicket, TicketActivity, Diagnosis,
    PartInventory, TicketPart, EventReport, now_utc,
)
from .schemas import (
    RegisterIn, LoginIn, EventCreateIn, EventUpdateIn, TicketCreateIn, TransitionIn,
    DiagnosisIn, InviteIn, AcceptInviteIn, PartCreateIn, PartUseIn,
)
from .security import (
    COOKIE_NAME, current_user, maybe_current_user, hash_password, verify_password,
    new_session, hash_secret, utc, require_same_origin,
)
from .realtime import manager

@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield

app = FastAPI(title="BENCHLINE API", version="0.1.0", description="Live repair event coordination", lifespan=lifespan)

@app.middleware("http")
async def security_headers(request: Request, call_next):
    if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
        try:
            require_same_origin(request)
        except HTTPException as exc:
            return Response(content=exc.detail, status_code=exc.status_code)
    # A modest database-backed ceiling protects API routes beyond the login endpoints.
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        limited_db = SessionLocal()
        try:
            rate_limit(limited_db, f"api:{get_client_ip(request)}", 300, 60)
        except HTTPException as exc:
            limited_db.close()
            return Response(content=exc.detail, status_code=exc.status_code)
        finally:
            if limited_db.is_active:
                limited_db.close()
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if os.getenv("COOKIE_SECURE", "false").lower() == "true":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def set_session_cookie(response: Response, token: str):
    secure = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, secure=secure, samesite="lax",
        max_age=int(os.getenv("SESSION_DAYS", "7")) * 86400, path="/",
    )


def require_membership(db: DBSession, event_id: str, user_id: str, roles: set[str] | None = None) -> EventMembership:
    membership = db.scalar(select(EventMembership).where(
        EventMembership.event_id == event_id, EventMembership.user_id == user_id
    ))
    if not membership or (roles and membership.role not in roles):
        raise HTTPException(403, "You do not have permission for this event")
    return membership


def add_activity(db: DBSession, ticket: RepairTicket, actor: User | None, old_status: str | None,
                 new_status: str, note: str = "", visitor_visible: bool = True):
    db.add(TicketActivity(
        ticket_id=ticket.id, actor_id=actor.id if actor else None,
        actor_label=actor.name if actor else "Visitor", old_status=old_status,
        new_status=new_status, note=note, visitor_visible=visitor_visible,
    ))


def ticket_public_payload(db: DBSession, ticket: RepairTicket) -> dict[str, Any]:
    tech = db.get(User, ticket.assigned_technician_id) if ticket.assigned_technician_id else None
    activities = db.scalars(select(TicketActivity).where(
        TicketActivity.ticket_id == ticket.id, TicketActivity.visitor_visible.is_(True)
    ).order_by(TicketActivity.created_at.asc())).all()
    return {
        "id": ticket.id,
        "ticket_number": ticket.ticket_number,
        "item_name": ticket.item_name,
        "category": ticket.category,
        "status": ticket.status,
        "version": ticket.version,
        "event_name": ticket.event.name,
        "venue": ticket.event.venue,
        "assigned_technician": tech.name if tech else None,
        "created_at": ticket.created_at.isoformat(),
        "updated_at": ticket.updated_at.isoformat(),
        "timeline": [{"status": a.new_status, "note": a.note, "at": a.created_at.isoformat()} for a in activities],
    }


def ticket_staff_payload(db: DBSession, ticket: RepairTicket) -> dict[str, Any]:
    tech = db.get(User, ticket.assigned_technician_id) if ticket.assigned_technician_id else None
    return {
        "id": ticket.id, "ticket_number": ticket.ticket_number, "visitor_name": ticket.visitor_name,
        "item_name": ticket.item_name, "category": ticket.category, "issue": ticket.issue,
        "priority": ticket.priority, "status": ticket.status, "version": ticket.version,
        "assigned_technician_id": ticket.assigned_technician_id,
        "assigned_technician": tech.name if tech else None,
        "created_at": ticket.created_at.isoformat(), "updated_at": ticket.updated_at.isoformat(),
    }


def notify_ticket(db: DBSession, ticket: RepairTicket, message_type: str = "ticket.updated"):
    payload = {"type": message_type, "ticket": ticket_staff_payload(db, ticket)}
    # Schedule the broadcast after the request commits. Background task is not required;
    # endpoints call this helper after commit and it is safe to publish to a zero-socket room.
    return payload


def rate_limit(db: DBSession, key: str, limit: int, seconds: int):
    now = now_utc()
    key_hash = hash_secret("rate:" + key)
    row = db.get(RateLimitBucket, key_hash)
    if row is None:
        row = RateLimitBucket(key_hash=key_hash, window_started_at=now, requests=1)
        db.add(row)
        try: db.commit()
        except IntegrityError:
            db.rollback()
            row = db.get(RateLimitBucket, key_hash)
    else:
        if (now - utc(row.window_started_at)).total_seconds() >= seconds:
            row.window_started_at, row.requests = now, 1
        else:
            row.requests += 1
        db.commit()
    if row and row.requests > limit:
        raise HTTPException(429, "Too many requests. Please try again shortly.")


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_login_lock(db: DBSession, key: str):
    row = db.get(LoginAttempt, key)
    if row and row.locked_until and utc(row.locked_until) > now_utc():
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.")


def record_login_failure(db: DBSession, key: str):
    now = now_utc()
    row = db.get(LoginAttempt, key)
    if not row:
        row = LoginAttempt(key_hash=key, failures=0, window_started_at=now)
        db.add(row)
    if (now - utc(row.window_started_at)).total_seconds() > 900:
        row.failures, row.window_started_at = 0, now
    row.failures += 1
    if row.failures >= 5:
        row.locked_until = now + timedelta(minutes=15)
    db.commit()


def clear_login_failures(db: DBSession, key: str):
    row = db.get(LoginAttempt, key)
    if row:
        db.delete(row)
        db.commit()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "BENCHLINE"}


# ------------------------- AUTHENTICATION -------------------------
@app.post("/api/auth/register", status_code=201)
def register(data: RegisterIn, request: Request, response: Response, db: DBSession = Depends(get_db)):
    rate_limit(db, f"register:{get_client_ip(request)}", 5, 3600)
    email = data.email.lower().strip()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, name=data.name.strip(), password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.flush()
        token = new_session(db, user)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists")
    set_session_cookie(response, token)
    return {"id": user.id, "email": user.email, "name": user.name, "role": "organiser"}


@app.post("/api/auth/login")
def login(data: LoginIn, request: Request, response: Response, db: DBSession = Depends(get_db)):
    email = data.email.lower().strip()
    key = hash_secret(f"login:{get_client_ip(request)}:{email}")
    check_login_lock(db, key)
    rate_limit(db, f"login:{get_client_ip(request)}", 20, 900)
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        record_login_failure(db, key)
        raise HTTPException(401, "Email or password is incorrect")
    clear_login_failures(db, key)
    token = new_session(db, user)
    db.commit()
    set_session_cookie(response, token)
    memberships = db.scalars(select(EventMembership).where(EventMembership.user_id == user.id)).all()
    roles = sorted({m.role for m in memberships})
    return {"id": user.id, "email": user.email, "name": user.name, "roles": roles,
            "memberships": [{"event_id": m.event_id, "role": m.role} for m in memberships]}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: DBSession = Depends(get_db), user: User = Depends(current_user)):
    session_id = getattr(request.state, "session_id", None)
    record = db.get(LoginSession, session_id) if session_id else None
    if record:
        record.revoked_at = now_utc()
        db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    memberships = db.scalars(select(EventMembership).where(EventMembership.user_id == user.id)).all()
    return {"id": user.id, "email": user.email, "name": user.name,
            "memberships": [{"event_id": m.event_id, "role": m.role} for m in memberships]}


@app.post("/api/auth/accept-invite", status_code=201)
def accept_invite(data: AcceptInviteIn, request: Request, response: Response, db: DBSession = Depends(get_db)):
    rate_limit(db, f"invite:{get_client_ip(request)}", 10, 3600)
    token_hash = hash_secret(data.token)
    invite = db.scalar(select(StaffInvite).where(StaffInvite.token_hash == token_hash))
    if not invite or invite.used_at or utc(invite.expires_at) <= now_utc():
        raise HTTPException(400, "Invitation is invalid or expired")
    email = invite.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists. Ask the organiser to invite the existing account.")
    user = User(email=email, name=data.name.strip(), password_hash=hash_password(data.password))
    db.add(user)
    db.flush()
    db.add(EventMembership(event_id=invite.event_id, user_id=user.id, role="technician"))
    invite.used_at = now_utc()
    session_token = new_session(db, user)
    db.commit()
    set_session_cookie(response, session_token)
    return {"id": user.id, "email": user.email, "name": user.name, "role": "technician",
            "memberships": [{"event_id": invite.event_id, "role": "technician"}]}


# ------------------------- EVENTS -------------------------
@app.post("/api/events", status_code=201)
def create_event(data: EventCreateIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    join_code = secrets.token_urlsafe(7).replace("-", "").replace("_", "")[:10].upper()
    event = RepairEvent(owner_id=user.id, name=data.name.strip(), venue=data.venue.strip(),
                        description=data.description.strip(), join_code=join_code,
                        capacity=data.capacity, status="draft")
    db.add(event)
    db.flush()
    db.add(EventMembership(event_id=event.id, user_id=user.id, role="organiser"))
    db.commit()
    return {"id": event.id, "name": event.name, "venue": event.venue, "join_code": event.join_code,
            "status": event.status, "capacity": event.capacity}


@app.get("/api/events/mine")
def my_events(user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    rows = db.execute(select(RepairEvent, EventMembership.role).join(EventMembership).where(EventMembership.user_id == user.id)).all()
    return [{"id": e.id, "name": e.name, "venue": e.venue, "status": e.status, "join_code": e.join_code,
             "role": role, "tickets_count": e.tickets_count, "capacity": e.capacity} for e, role in rows]


@app.get("/api/events/{event_id}")
def event_detail(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    event = db.get(RepairEvent, event_id)
    if not event: raise HTTPException(404, "Event not found")
    membership = require_membership(db, event_id, user.id)
    return {"id": event.id, "name": event.name, "venue": event.venue, "description": event.description,
            "join_code": event.join_code, "status": event.status, "capacity": event.capacity,
            "tickets_count": event.tickets_count, "role": membership.role}


@app.patch("/api/events/{event_id}")
def update_event(event_id: str, data: EventUpdateIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    event = db.get(RepairEvent, event_id)
    if not event: raise HTTPException(404, "Event not found")
    require_membership(db, event_id, user.id, {"organiser"})
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None: setattr(event, key, value.strip() if isinstance(value, str) else value)
    db.commit()
    return {"id": event.id, "name": event.name, "venue": event.venue, "description": event.description,
            "capacity": event.capacity, "status": event.status}


@app.post("/api/events/{event_id}/open")
def open_event(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    event = db.get(RepairEvent, event_id)
    if not event: raise HTTPException(404, "Event not found")
    require_membership(db, event_id, user.id, {"organiser"})
    if event.status == "closed": raise HTTPException(409, "Closed events cannot be reopened")
    event.status = "open"
    db.commit()
    return {"status": event.status, "join_url": f"/e/{event.join_code}"}


@app.post("/api/events/{event_id}/close")
def close_event(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    event = db.get(RepairEvent, event_id)
    if not event: raise HTTPException(404, "Event not found")
    require_membership(db, event_id, user.id, {"organiser"})
    event.status = "closed"
    db.commit()
    return {"status": "closed"}


@app.get("/api/public/events/{join_code}")
def public_event(join_code: str, db: DBSession = Depends(get_db)):
    event = db.scalar(select(RepairEvent).where(RepairEvent.join_code == join_code.upper()))
    if not event or event.status != "open": raise HTTPException(404, "This repair event is not accepting registrations")
    return {"name": event.name, "venue": event.venue, "description": event.description,
            "status": event.status, "spots_remaining": max(0, event.capacity - event.tickets_count),
            "categories": ["Electronics", "Small appliances", "Bicycles", "Clothing", "Other"]}


@app.post("/api/events/{event_id}/invites", status_code=201)
def create_invite(event_id: str, data: InviteIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    event = db.get(RepairEvent, event_id)
    if not event: raise HTTPException(404, "Event not found")
    require_membership(db, event_id, user.id, {"organiser"})
    raw = secrets.token_urlsafe(32)
    invite = StaffInvite(event_id=event_id, email=data.email.lower(), token_hash=hash_secret(raw), expires_at=now_utc()+timedelta(days=3))
    db.add(invite)
    db.commit()
    return {"email": invite.email, "invite_token": raw, "expires_at": invite.expires_at.isoformat(),
            "accept_path": f"/accept-invite?token={raw}"}


# ------------------------- VISITOR TICKETS -------------------------
@app.post("/api/public/events/{join_code}/tickets", status_code=201)
async def create_ticket(join_code: str, data: TicketCreateIn, request: Request, db: DBSession = Depends(get_db)):
    rate_limit(db, f"public-ticket:{get_client_ip(request)}", 12, 3600)
    event = db.scalar(select(RepairEvent).where(RepairEvent.join_code == join_code.upper()))
    if not event or event.status != "open": raise HTTPException(404, "This repair event is not accepting registrations")
    # Atomic capacity check and ticket counter. Concurrent registrations cannot exceed event capacity.
    count_result = db.execute(update(RepairEvent).where(
        RepairEvent.id == event.id, RepairEvent.status == "open",
        RepairEvent.tickets_count < RepairEvent.capacity
    ).values(tickets_count=RepairEvent.tickets_count + 1).returning(RepairEvent.tickets_count)).first()
    if not count_result:
        db.rollback()
        raise HTTPException(409, "This event has reached its registration limit")
    number = int(count_result[0])
    raw_tracking = secrets.token_urlsafe(32)
    ticket = RepairTicket(
        event_id=event.id, ticket_number=f"BEN-{number:04d}", tracking_token_hash=hash_secret(raw_tracking),
        visitor_name=data.visitor_name.strip(), item_name=data.item_name.strip(), category=data.category.strip(),
        issue=data.issue.strip(), priority=data.priority, status="submitted", version=1,
    )
    db.add(ticket)
    db.flush()
    add_activity(db, ticket, None, None, "submitted", "Your repair request was received.", True)
    try: db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Could not register this item. Please try again.")
    db.refresh(ticket)
    await manager.publish(event.id, ticket.id, {"type":"ticket.created", "ticket":ticket_staff_payload(db,ticket)})
    return {"ticket_number": ticket.ticket_number, "tracking_token": raw_tracking,
            "tracking_path": f"/track/{ticket.ticket_number}?token={raw_tracking}",
            "status": ticket.status, "item_name": ticket.item_name}


@app.get("/api/public/tickets/{ticket_number}")
def public_ticket(ticket_number: str, token: str, db: DBSession = Depends(get_db)):
    ticket = db.scalar(select(RepairTicket).where(RepairTicket.ticket_number == ticket_number.upper()))
    if not ticket or not secrets.compare_digest(ticket.tracking_token_hash, hash_secret(token)):
        raise HTTPException(404, "Ticket not found")
    return ticket_public_payload(db, ticket)


@app.post("/api/public/tickets/{ticket_number}/collect")
async def collect_ticket(ticket_number: str, token: str, request: Request, db: DBSession = Depends(get_db)):
    rate_limit(db, f"collect:{get_client_ip(request)}", 10, 3600)
    ticket = db.scalar(select(RepairTicket).where(RepairTicket.ticket_number == ticket_number.upper()))
    if not ticket or not secrets.compare_digest(ticket.tracking_token_hash, hash_secret(token)):
        raise HTTPException(404, "Ticket not found")
    old = ticket.status
    result = db.execute(update(RepairTicket).where(
        RepairTicket.id == ticket.id, RepairTicket.status == "ready_for_pickup", RepairTicket.version == ticket.version
    ).values(status="collected", version=RepairTicket.version + 1, updated_at=now_utc()).returning(RepairTicket.id))
    if not result.first():
        db.rollback()
        raise HTTPException(409, "This item is not ready for collection or has already been collected")
    ticket.status = "collected"
    ticket.version += 1
    add_activity(db, ticket, None, old, "collected", "You confirmed collection. Thank you for keeping it in use!", True)
    db.commit()
    await manager.publish(ticket.event_id, ticket.id, {"type":"ticket.updated", "ticket":ticket_staff_payload(db,ticket)})
    return ticket_public_payload(db, ticket)


# ------------------------- STAFF QUEUE AND REPAIR WORKFLOW -------------------------
@app.get("/api/events/{event_id}/tickets")
def event_tickets(event_id: str, status: str | None = None, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    require_membership(db, event_id, user.id)
    query = select(RepairTicket).where(RepairTicket.event_id == event_id)
    if status: query = query.where(RepairTicket.status == status)
    rows = db.scalars(query.order_by(RepairTicket.created_at.asc())).all()
    return [ticket_staff_payload(db, t) for t in rows]


@app.get("/api/technician/jobs")
def technician_jobs(user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    memberships = db.scalars(select(EventMembership).where(EventMembership.user_id == user.id, EventMembership.role == "technician")).all()
    event_ids = [m.event_id for m in memberships]
    if not event_ids: return {"available": [], "mine": []}
    available = db.scalars(select(RepairTicket).where(RepairTicket.event_id.in_(event_ids), RepairTicket.status == "queued", RepairTicket.assigned_technician_id.is_(None)).order_by(RepairTicket.created_at.asc())).all()
    mine = db.scalars(select(RepairTicket).where(RepairTicket.assigned_technician_id == user.id, RepairTicket.status.in_(["claimed","diagnosing","repairing","waiting_for_parts"]))).all()
    return {"available": [ticket_staff_payload(db,t) for t in available], "mine": [ticket_staff_payload(db,t) for t in mine]}


@app.post("/api/tickets/{ticket_id}/claim")
async def claim_ticket(ticket_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    ticket = db.get(RepairTicket, ticket_id)
    if not ticket: raise HTTPException(404, "Ticket not found")
    require_membership(db, ticket.event_id, user.id, {"technician"})
    active = db.scalar(select(RepairTicket.id).where(
        RepairTicket.assigned_technician_id == user.id,
        RepairTicket.status.in_(["claimed","diagnosing","repairing","waiting_for_parts"])
    ).limit(1))
    if active: raise HTTPException(409, "You already have an active repair. Finish or release it first.")
    result = db.execute(update(RepairTicket).where(
        RepairTicket.id == ticket_id, RepairTicket.status == "queued",
        RepairTicket.assigned_technician_id.is_(None)
    ).values(assigned_technician_id=user.id, status="claimed", version=RepairTicket.version + 1,
             updated_at=now_utc()).returning(RepairTicket.id))
    if not result.first():
        db.rollback()
        raise HTTPException(409, "This repair was already claimed or is no longer available")
    db.refresh(ticket)
    add_activity(db, ticket, user, "queued", "claimed", f"{user.name} accepted the repair.", True)
    try: db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You already have another active repair")
    db.refresh(ticket)
    payload = {"type":"ticket.updated", "ticket":ticket_staff_payload(db,ticket)}
    await manager.publish(ticket.event_id, ticket.id, payload)
    return payload["ticket"]


@app.post("/api/tickets/{ticket_id}/release")
async def release_ticket(ticket_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    ticket = db.get(RepairTicket, ticket_id)
    if not ticket: raise HTTPException(404, "Ticket not found")
    membership = require_membership(db, ticket.event_id, user.id)
    if membership.role != "organiser" and ticket.assigned_technician_id != user.id:
        raise HTTPException(403, "Only the assigned technician or organiser can release this repair")
    if ticket.status != "claimed": raise HTTPException(409, "Only a newly claimed repair can be released")
    old, old_version = ticket.status, ticket.version
    result = db.execute(update(RepairTicket).where(RepairTicket.id == ticket.id, RepairTicket.version == old_version, RepairTicket.status == "claimed")
        .values(status="queued", assigned_technician_id=None, version=RepairTicket.version+1, updated_at=now_utc()).returning(RepairTicket.id))
    if not result.first(): db.rollback(); raise HTTPException(409, "Ticket changed. Refresh and try again.")
    ticket.status, ticket.assigned_technician_id, ticket.version = "queued", None, old_version+1
    add_activity(db, ticket, user, old, "queued", "Repair returned to the queue.", True)
    db.commit()
    await manager.publish(ticket.event_id,ticket.id,{"type":"ticket.updated","ticket":ticket_staff_payload(db,ticket)})
    return ticket_staff_payload(db,ticket)


ALLOWED_TRANSITIONS = {
    "organiser": {
        "submitted": {"triaged", "cancelled"},
        "triaged": {"queued", "cancelled"},
        "queued": {"cancelled"},
    },
    "technician": {
        "claimed": {"diagnosing"},
        "diagnosing": {"repairing", "waiting_for_parts", "not_repairable"},
        "repairing": {"waiting_for_parts", "ready_for_pickup", "not_repairable"},
        "waiting_for_parts": {"repairing", "not_repairable"},
    }
}

@app.post("/api/tickets/{ticket_id}/transition")
async def transition_ticket(ticket_id: str, data: TransitionIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    ticket = db.get(RepairTicket, ticket_id)
    if not ticket: raise HTTPException(404, "Ticket not found")
    membership = require_membership(db, ticket.event_id, user.id)
    role = membership.role
    if role == "technician" and ticket.assigned_technician_id != user.id:
        raise HTTPException(403, "Only the assigned technician can update this repair")
    allowed = ALLOWED_TRANSITIONS.get(role, {}).get(ticket.status, set())
    if data.status not in allowed:
        raise HTTPException(409, f"Invalid status transition from {ticket.status} to {data.status}")
    if ticket.version != data.expected_version:
        raise HTTPException(409, "This ticket changed in another session. Reload the latest version.")
    old = ticket.status
    result = db.execute(update(RepairTicket).where(
        RepairTicket.id == ticket.id, RepairTicket.version == data.expected_version, RepairTicket.status == old
    ).values(status=data.status, version=RepairTicket.version+1, updated_at=now_utc()).returning(RepairTicket.id))
    if not result.first():
        db.rollback()
        raise HTTPException(409, "This ticket changed in another session. Reload the latest version.")
    ticket.status, ticket.version = data.status, data.expected_version+1
    add_activity(db, ticket, user, old, data.status, data.note.strip(), data.visitor_message)
    db.commit()
    await manager.publish(ticket.event_id, ticket.id, {"type":"ticket.updated", "ticket":ticket_staff_payload(db,ticket)})
    return ticket_staff_payload(db,ticket)


@app.post("/api/tickets/{ticket_id}/diagnosis", status_code=201)
def save_diagnosis(ticket_id: str, data: DiagnosisIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    ticket = db.get(RepairTicket, ticket_id)
    if not ticket: raise HTTPException(404, "Ticket not found")
    require_membership(db, ticket.event_id, user.id, {"technician"})
    if ticket.assigned_technician_id != user.id or ticket.status not in {"claimed", "diagnosing"}:
        raise HTTPException(403, "Diagnosis can only be recorded by the assigned technician during diagnosis")
    diagnosis = Diagnosis(ticket_id=ticket.id, technician_id=user.id, findings=data.findings.strip(), repairability=data.repairability)
    db.add(diagnosis)
    db.commit()
    return {"id": diagnosis.id, "findings": diagnosis.findings, "repairability": diagnosis.repairability}


# ------------------------- INVENTORY -------------------------
@app.get("/api/events/{event_id}/parts")
def list_parts(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    require_membership(db, event_id, user.id)
    rows = db.scalars(select(PartInventory).where(PartInventory.event_id == event_id).order_by(PartInventory.part_name)).all()
    return [{"id": p.id, "part_name": p.part_name, "quantity_available": p.quantity_available} for p in rows]


@app.post("/api/events/{event_id}/parts", status_code=201)
def create_part(event_id: str, data: PartCreateIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    require_membership(db, event_id, user.id, {"organiser"})
    part = PartInventory(event_id=event_id, part_name=data.part_name.strip(), quantity_available=data.quantity)
    db.add(part); db.commit()
    return {"id": part.id, "part_name": part.part_name, "quantity_available": part.quantity_available}


@app.post("/api/tickets/{ticket_id}/parts", status_code=201)
def use_part(ticket_id: str, data: PartUseIn, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    ticket = db.get(RepairTicket, ticket_id)
    if not ticket: raise HTTPException(404, "Ticket not found")
    require_membership(db, ticket.event_id, user.id, {"technician"})
    if ticket.assigned_technician_id != user.id:
        raise HTTPException(403, "Only the assigned technician can use parts on this ticket")
    part = db.get(PartInventory, data.part_id)
    if not part or part.event_id != ticket.event_id: raise HTTPException(404, "Part not found")
    result = db.execute(update(PartInventory).where(
        PartInventory.id == part.id, PartInventory.quantity_available >= data.quantity
    ).values(quantity_available=PartInventory.quantity_available-data.quantity).returning(PartInventory.id))
    if not result.first(): db.rollback(); raise HTTPException(409, "Insufficient part stock")
    usage = TicketPart(ticket_id=ticket.id, part_id=part.id, quantity_used=data.quantity)
    db.add(usage); db.commit()
    db.refresh(part)
    return {"part_id": part.id, "quantity_used": data.quantity, "quantity_remaining": part.quantity_available}


# ------------------------- REPORTING -------------------------
@app.get("/api/events/{event_id}/summary")
def event_summary(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    require_membership(db, event_id, user.id, {"organiser"})
    event = db.get(RepairEvent, event_id)
    tickets = db.scalars(select(RepairTicket).where(RepairTicket.event_id == event_id)).all()
    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for t in tickets:
        by_status[t.status] = by_status.get(t.status, 0) + 1
        by_category[t.category] = by_category.get(t.category, 0) + 1
    complete = by_status.get("collected", 0)
    repaired = by_status.get("ready_for_pickup", 0) + complete
    not_repaired = by_status.get("not_repairable", 0)
    parts_used = db.scalar(select(func.coalesce(func.sum(TicketPart.quantity_used), 0)).join(RepairTicket).where(RepairTicket.event_id == event_id)) or 0
    report = {
        "event": {"id": event.id, "name": event.name, "venue": event.venue, "status": event.status},
        "total_registered": len(tickets), "collected": complete, "repaired_or_ready": repaired,
        "not_repairable": not_repaired, "active": sum(by_status.get(s,0) for s in ["claimed","diagnosing","repairing","waiting_for_parts"]),
        "waiting": sum(by_status.get(s,0) for s in ["submitted","triaged","queued"]),
        "by_status": by_status, "by_category": by_category, "parts_used": int(parts_used),
        "repair_completion_rate": round((repaired / len(tickets))*100, 1) if tickets else 0,
    }
    db.add(EventReport(event_id=event_id, metrics=report))
    db.commit()
    return report


@app.get("/api/events/{event_id}/report.csv")
def event_report_csv(event_id: str, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    require_membership(db, event_id, user.id, {"organiser"})
    tickets = db.scalars(select(RepairTicket).where(RepairTicket.event_id == event_id).order_by(RepairTicket.ticket_number)).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Ticket", "Item", "Category", "Status", "Priority", "Created", "Updated"])
    for t in tickets:
        writer.writerow([t.ticket_number,t.item_name,t.category,t.status,t.priority,t.created_at.isoformat(),t.updated_at.isoformat()])
    buffer.seek(0)
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=benchline-{event_id[:8]}.csv"})


# ------------------------- DEMO DATA -------------------------
@app.post("/api/demo/seed")
def seed_demo(db: DBSession = Depends(get_db)):
    if os.getenv("ENABLE_DEMO_SEED", "false").lower() != "true":
        raise HTTPException(404, "Demo data is disabled")
    demo_email = os.getenv("DEMO_ORGANISER_EMAIL", "organiser@benchline.demo").lower()
    demo_password = os.getenv("DEMO_PASSWORD", "BenchlineDemo!2026")
    owner = db.scalar(select(User).where(User.email == demo_email))
    if not owner:
        owner = User(email=demo_email, name="Alex Morgan", password_hash=hash_password(demo_password))
        db.add(owner); db.flush()
    event = db.scalar(select(RepairEvent).where(RepairEvent.owner_id == owner.id, RepairEvent.name == "Saturday Repair Café — Demo"))
    if not event:
        code = "DEMO2026"
        event = RepairEvent(owner_id=owner.id, name="Saturday Repair Café — Demo", venue="Riverside Community Workshop", description="A sample repair event for exploring BENCHLINE.", join_code=code, status="open", capacity=80)
        db.add(event); db.flush()
        db.add(EventMembership(event_id=event.id, user_id=owner.id, role="organiser"))
        techs = []
        for email, name in [("sam@benchline.demo","Sam Rivera"),("jules@benchline.demo","Jules Patel")]:
            tech = db.scalar(select(User).where(User.email == email))
            if not tech:
                tech = User(email=email, name=name, password_hash=hash_password(demo_password)); db.add(tech); db.flush()
            db.add(EventMembership(event_id=event.id, user_id=tech.id, role="technician")); techs.append(tech)
        samples = [
            ("Maya Chen","Desk lamp","Small appliances","Lamp flickers when the cable moves","queued",None),
            ("Noah Williams","Bluetooth speaker","Electronics","Powers on but no audio from either speaker","claimed",techs[0].id),
            ("Priya Shah","City bicycle","Bicycles","Rear brake cable has frayed near the lever","repairing",techs[1].id),
            ("Liam Brooks","Denim jacket","Clothing","Seam has opened along the left pocket","submitted",None),
        ]
        for index, (visitor,item,category,issue,status,tech_id) in enumerate(samples,1):
            ticket = RepairTicket(event_id=event.id,ticket_number=f"BEN-{index:04d}",tracking_token_hash=hash_secret(secrets.token_urlsafe(32)),visitor_name=visitor,item_name=item,category=category,issue=issue,status=status,assigned_technician_id=tech_id,version=1)
            db.add(ticket); db.flush()
            add_activity(db,ticket,None,None,"submitted","Repair request received.",True)
            if status != "submitted": add_activity(db,ticket,owner,"submitted",status,"Sample workflow state.",True)
        event.tickets_count = len(samples)
        db.add(PartInventory(event_id=event.id,part_name="Universal cable",quantity_available=6))
        db.add(PartInventory(event_id=event.id,part_name="Brake inner wire",quantity_available=3))
        db.add(PartInventory(event_id=event.id,part_name="Heat-shrink tubing",quantity_available=12))
        db.commit()
    return {"event_id": event.id, "event_name": event.name, "join_code": event.join_code,
            "public_event_path": f"/e/{event.join_code}",
            "organiser": {"email": demo_email, "password": demo_password},
            "technicians": [{"email":"sam@benchline.demo","password":demo_password},{"email":"jules@benchline.demo","password":demo_password}],
            "note": "Demo-only accounts. Disable ENABLE_DEMO_SEED in production."}


# ------------------------- WEBSOCKETS -------------------------
@app.websocket("/ws/events/{event_id}")
async def event_socket(websocket: WebSocket, event_id: str):
    token = websocket.cookies.get("benchline_session")
    db = SessionLocal()
    try:
        record = db.scalar(select(LoginSession).where(LoginSession.token_hash == hash_secret(token or ""), LoginSession.revoked_at.is_(None)))
        if not record or utc(record.expires_at) <= now_utc():
            await websocket.close(code=4401); return
        if not db.scalar(select(EventMembership.id).where(EventMembership.event_id == event_id, EventMembership.user_id == record.user_id)):
            await websocket.close(code=4403); return
        await manager.connect_event(event_id, websocket)
        await websocket.send_json({"type":"connected", "event_id":event_id})
        while True: await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)
        db.close()


@app.websocket("/ws/tickets/{ticket_number}")
async def ticket_socket(websocket: WebSocket, ticket_number: str, token: str):
    db = SessionLocal()
    try:
        ticket = db.scalar(select(RepairTicket).where(RepairTicket.ticket_number == ticket_number.upper()))
        if not ticket or not secrets.compare_digest(ticket.tracking_token_hash, hash_secret(token)):
            await websocket.close(code=4404); return
        await manager.connect_ticket(ticket.id, websocket)
        await websocket.send_json({"type":"connected", "ticket_number":ticket.ticket_number})
        while True: await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)
        db.close()


# Serve production-built React assets and provide an SPA fallback for BrowserRouter paths.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    assets_dir = DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    def frontend_fallback(full_path: str):
        candidate = (DIST / full_path).resolve()
        if candidate.is_file() and DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        index_file = DIST / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        raise HTTPException(404, "Frontend build not found")
