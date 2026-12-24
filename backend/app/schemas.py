from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=12, max_length=128)

class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

class EventCreateIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    venue: str = Field(min_length=2, max_length=180)
    description: str = Field(default="", max_length=600)
    capacity: int = Field(default=100, ge=1, le=1000)

class EventUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=120)
    venue: str | None = Field(default=None, min_length=2, max_length=180)
    description: str | None = Field(default=None, max_length=600)
    capacity: int | None = Field(default=None, ge=1, le=1000)

class TicketCreateIn(BaseModel):
    visitor_name: str = Field(min_length=2, max_length=100)
    item_name: str = Field(min_length=2, max_length=120)
    category: str = Field(min_length=2, max_length=60)
    issue: str = Field(min_length=8, max_length=1000)
    priority: str = Field(default="normal", pattern="^(low|normal|high)$")

class TransitionIn(BaseModel):
    status: str = Field(pattern="^(triaged|queued|diagnosing|repairing|waiting_for_parts|ready_for_pickup|not_repairable|cancelled)$")
    expected_version: int = Field(ge=1)
    note: str = Field(default="", max_length=500)
    visitor_message: bool = False

class DiagnosisIn(BaseModel):
    findings: str = Field(min_length=5, max_length=1500)
    repairability: str = Field(pattern="^(repairable|parts_required|not_repairable)$")

class InviteIn(BaseModel):
    email: EmailStr

class AcceptInviteIn(BaseModel):
    token: str = Field(min_length=24, max_length=256)
    name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=12, max_length=128)

class PartCreateIn(BaseModel):
    part_name: str = Field(min_length=2, max_length=120)
    quantity: int = Field(ge=0, le=10000)

class PartUseIn(BaseModel):
    part_id: str
    quantity: int = Field(ge=1, le=100)

class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    ticket_number: str
    visitor_name: str
    item_name: str
    category: str
    issue: str
    priority: str
    status: str
    assigned_technician_id: str | None
    version: int
    created_at: datetime
    updated_at: datetime

class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    venue: str
    description: str
    join_code: str
    status: str
    capacity: int
    created_at: datetime

class UserOut(BaseModel):
    id: str
    email: EmailStr
    name: str
    role: str | None = None
