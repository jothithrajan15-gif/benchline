from __future__ import annotations
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import String, Integer, Boolean, DateTime, ForeignKey, Text, UniqueConstraint, CheckConstraint, Index, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import expression
from .db import Base


def uid() -> str:
    return str(uuid4())

def now_utc() -> datetime:
    return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    memberships: Mapped[list["EventMembership"]] = relationship(back_populates="user")

class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class RateLimitBucket(Base):
    __tablename__ = "rate_limit_buckets"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

class RepairEvent(Base):
    __tablename__ = "repair_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    venue: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(String(600), default="")
    join_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, default=100)
    tickets_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    memberships: Mapped[list["EventMembership"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    tickets: Mapped[list["RepairTicket"]] = relationship(back_populates="event")

class EventMembership(Base):
    __tablename__ = "event_memberships"
    __table_args__ = (UniqueConstraint("event_id", "user_id", name="uq_event_member"), CheckConstraint("role IN ('organiser','technician')", name="ck_membership_role"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("repair_events.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    event: Mapped[RepairEvent] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(back_populates="memberships")

class StaffInvite(Base):
    __tablename__ = "staff_invites"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("repair_events.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

class RepairTicket(Base):
    __tablename__ = "repair_tickets"
    __table_args__ = (
        UniqueConstraint("event_id", "ticket_number", name="uq_event_ticket_number"),
        CheckConstraint("status IN ('submitted','triaged','queued','claimed','diagnosing','repairing','waiting_for_parts','ready_for_pickup','collected','not_repairable','cancelled')", name="ck_ticket_status"),
        CheckConstraint("priority IN ('low','normal','high')", name="ck_ticket_priority"),
        CheckConstraint("version >= 1", name="ck_ticket_version"),
        # A technician can have at most one active assignment across the entire system.
        Index("uq_technician_one_active_ticket", "assigned_technician_id", unique=True,
              sqlite_where=expression.text("assigned_technician_id IS NOT NULL AND status IN ('claimed','diagnosing','repairing','waiting_for_parts')"),
              postgresql_where=expression.text("assigned_technician_id IS NOT NULL AND status IN ('claimed','diagnosing','repairing','waiting_for_parts')")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("repair_events.id", ondelete="CASCADE"), index=True)
    ticket_number: Mapped[str] = mapped_column(String(20))
    tracking_token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    visitor_name: Mapped[str] = mapped_column(String(100))
    item_name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(60))
    issue: Mapped[str] = mapped_column(String(1000))
    priority: Mapped[str] = mapped_column(String(12), default="normal")
    status: Mapped[str] = mapped_column(String(24), default="submitted", index=True)
    assigned_technician_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    event: Mapped[RepairEvent] = relationship(back_populates="tickets")
    activities: Mapped[list["TicketActivity"]] = relationship(back_populates="ticket", cascade="all, delete-orphan")
    diagnoses: Mapped[list["Diagnosis"]] = relationship(back_populates="ticket", cascade="all, delete-orphan")
    parts: Mapped[list["TicketPart"]] = relationship(back_populates="ticket", cascade="all, delete-orphan")

class TicketActivity(Base):
    __tablename__ = "ticket_activity"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("repair_tickets.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(100), default="Visitor")
    old_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_status: Mapped[str] = mapped_column(String(24))
    note: Mapped[str] = mapped_column(String(500), default="")
    visitor_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    ticket: Mapped[RepairTicket] = relationship(back_populates="activities")

class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("repair_tickets.id", ondelete="CASCADE"), index=True)
    technician_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    findings: Mapped[str] = mapped_column(String(1500))
    repairability: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    ticket: Mapped[RepairTicket] = relationship(back_populates="diagnoses")

class PartInventory(Base):
    __tablename__ = "parts_inventory"
    __table_args__ = (CheckConstraint("quantity_available >= 0", name="ck_part_nonnegative"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("repair_events.id", ondelete="CASCADE"), index=True)
    part_name: Mapped[str] = mapped_column(String(120))
    quantity_available: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

class TicketPart(Base):
    __tablename__ = "ticket_parts"
    __table_args__ = (CheckConstraint("quantity_used > 0", name="ck_part_usage_positive"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("repair_tickets.id", ondelete="CASCADE"), index=True)
    part_id: Mapped[str] = mapped_column(ForeignKey("parts_inventory.id", ondelete="RESTRICT"), index=True)
    quantity_used: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    ticket: Mapped[RepairTicket] = relationship(back_populates="parts")

class EventReport(Base):
    __tablename__ = "event_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(ForeignKey("repair_events.id", ondelete="CASCADE"), index=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    metrics: Mapped[dict] = mapped_column(JSON)
