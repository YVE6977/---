from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MessageRole(str, Enum):
    """Roles supported by the conversation model."""

    USER = "user"
    ASSISTANT = "assistant"


class ISO14064Category(str, Enum):
    """The six indirect/direct emission categories in ISO 14064-1."""

    CATEGORY_1 = "類別一：直接溫室氣體排放"
    CATEGORY_2 = "類別二：輸入能源間接溫室氣體排放"
    CATEGORY_3 = "類別三：運輸造成的間接溫室氣體排放"
    CATEGORY_4 = "類別四：組織使用的產品所產生的間接溫室氣體排放"
    CATEGORY_5 = "類別五：使用組織產品所產生的間接溫室氣體排放"
    CATEGORY_6 = "類別六：其他間接溫室氣體排放"


class GHGScope(str, Enum):
    SCOPE_1 = "Scope 1"
    SCOPE_2 = "Scope 2"
    SCOPE_3 = "Scope 3"


class GHGScope3Category(str, Enum):
    PURCHASED_GOODS = "Category 1: Purchased Goods and Services"
    CAPITAL_GOODS = "Category 2: Capital Goods"
    FUEL_ENERGY = "Category 3: Fuel- and Energy-Related Activities"
    UPSTREAM_TRANSPORT = "Category 4: Upstream Transportation and Distribution"
    WASTE = "Category 5: Waste Generated in Operations"
    BUSINESS_TRAVEL = "Category 6: Business Travel"
    EMPLOYEE_COMMUTING = "Category 7: Employee Commuting"
    UPSTREAM_LEASED = "Category 8: Upstream Leased Assets"
    DOWNSTREAM_TRANSPORT = "Category 9: Downstream Transportation and Distribution"
    PROCESSING_SOLD = "Category 10: Processing of Sold Products"
    USE_SOLD = "Category 11: Use of Sold Products"
    END_OF_LIFE_SOLD = "Category 12: End-of-Life Treatment of Sold Products"
    DOWNSTREAM_LEASED = "Category 13: Downstream Leased Assets"
    FRANCHISES = "Category 14: Franchises"
    INVESTMENTS = "Category 15: Investments"


def _validate_non_empty(value: str) -> str:
    if not value.strip():
        raise ValueError("不可為空字串")
    return value.strip()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        # SQLite returns timezone-aware UTC values as naive datetimes. Treat
        # those ORM values as UTC while keeping all schema output in UTC.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class SchemaBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ChatStartRequest(SchemaBase):
    """Input for starting an assessment conversation."""

    message: str = Field(..., min_length=1, max_length=2000)

    _validate_message = field_validator("message")(_validate_non_empty)


class ChatStartResponse(SchemaBase):
    """Basic information returned after a conversation is started."""

    session_id: int = Field(..., gt=0)
    created_at: datetime

    _normalize_created_at = field_validator("created_at")(_as_utc)


class ChatMessageRequest(SchemaBase):
    """Input for adding a user message to an existing session."""

    session_id: int = Field(..., gt=0)
    content: str = Field(..., min_length=1, max_length=20000)

    _validate_content = field_validator("content")(_validate_non_empty)


class DisplayResult(BaseModel):
    """Short, frontend-safe result for one emission-source judgment."""

    emission_source_name: str = Field(..., min_length=1, max_length=255)
    judgment_status: Literal["confirmed", "pending_confirmation", "insufficient_information"]
    iso_category: Optional[ISO14064Category] = None
    ghg_scope: Optional[GHGScope] = None
    ghg_scope3_category: Optional[GHGScope3Category] = None
    activity_data: Optional[Dict[str, Any]] = None
    pending_items: List[str] = Field(default_factory=list)

    _validate_name = field_validator("emission_source_name")(_validate_non_empty)

    @model_validator(mode="after")
    def validate_scope3_category(self) -> "DisplayResult":
        if self.ghg_scope3_category is not None and self.ghg_scope != GHGScope.SCOPE_3:
            raise ValueError("Scope 3 Category 只能用於 Scope 3")
        return self


class VerificationRecord(BaseModel):
    """Backend-only audit record for an emission-source judgment."""

    iso_reasoning: Optional[str] = None
    iso_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    ghg_reasoning: Optional[str] = None
    ghg_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    standards_basis: List[str] = Field(default_factory=list)
    document_references: List[Dict[str, Any]] = Field(default_factory=list)
    citation_evidence: List[Dict[str, Any]] = Field(default_factory=list)
    verification_result: Optional[str] = None
    judgment_log: List[Dict[str, Any]] = Field(default_factory=list)


class ChatMessageResponse(SchemaBase):
    """AI response message returned for a conversation session."""

    session_id: int = Field(..., gt=0)
    role: MessageRole = MessageRole.ASSISTANT
    content: str = Field(..., min_length=1, max_length=20000)
    created_at: datetime
    sources: List["ChatSource"] = Field(default_factory=list)
    display_result: Optional[DisplayResult] = None

    _validate_content = field_validator("content")(_validate_non_empty)
    _normalize_created_at = field_validator("created_at")(_as_utc)


class MessageResponse(SchemaBase):
    """A stored conversation message included in a session response."""

    id: int = Field(..., gt=0)
    session_id: int = Field(..., gt=0)
    role: MessageRole
    content: str = Field(..., min_length=1, max_length=2000)
    created_at: datetime

    _validate_content = field_validator("content")(_validate_non_empty)
    _normalize_created_at = field_validator("created_at")(_as_utc)


class ChatSessionResponse(SchemaBase):
    """Conversation metadata and its stored messages."""

    session_id: int = Field(..., gt=0)
    created_at: datetime
    updated_at: datetime
    messages: List[MessageResponse] = Field(default_factory=list)

    _normalize_created_at = field_validator("created_at", "updated_at")(_as_utc)


class EmissionSourceResponse(SchemaBase):
    """An emission source classified under ISO 14064-1."""

    id: int = Field(..., gt=0)
    assessment_id: int = Field(..., gt=0)
    name: str = Field(..., min_length=1, max_length=255)
    category: Optional[ISO14064Category] = None
    iso_category: Optional[ISO14064Category] = None
    iso_reasoning: Optional[str] = None
    iso_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    ghg_scope: Optional[GHGScope] = None
    ghg_scope3_category: Optional[GHGScope3Category] = None
    ghg_reasoning: Optional[str] = None
    ghg_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    description: Optional[str] = Field(default=None, max_length=5000)
    reasoning: Optional[str] = Field(default=None, max_length=5000)
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    activity_data: Optional[Dict[str, Any]] = None
    pending_items: List[str] = Field(default_factory=list)
    evidence: Optional[Dict[str, Any]] = None
    created_at: datetime

    _validate_name = field_validator("name")(_validate_non_empty)
    _normalize_created_at = field_validator("created_at")(_as_utc)

    @model_validator(mode="after")
    def validate_ghg_scope3_category(self) -> "EmissionSourceResponse":
        if self.ghg_scope3_category is not None and self.ghg_scope != GHGScope.SCOPE_3:
            raise ValueError("Scope 3 Category 只能用於 Scope 3")
        return self


class AssessmentEmissionSourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=5000)
    iso_category: Optional[ISO14064Category] = None
    iso_reasoning: Optional[str] = None
    iso_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    ghg_scope: Optional[GHGScope] = None
    ghg_scope3_category: Optional[GHGScope3Category] = None
    ghg_reasoning: Optional[str] = None
    ghg_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    activity_data: Optional[Dict[str, Any]] = None
    pending_items: List[str] = Field(default_factory=list)
    evidence: Optional[Dict[str, Any]] = None
    display_result: Optional[DisplayResult] = None
    verification_record: Optional[VerificationRecord] = None

    _validate_name = field_validator("name")(_validate_non_empty)

    @model_validator(mode="after")
    def validate_scope3_category(self) -> "AssessmentEmissionSourceInput":
        if self.ghg_scope3_category is not None and self.ghg_scope != GHGScope.SCOPE_3:
            raise ValueError("Scope 3 Category 只能用於 Scope 3")
        return self


class AssessmentCompleteRequest(BaseModel):
    session_id: int = Field(..., gt=0)
    organization_name: Optional[str] = Field(default=None, max_length=255)
    organizational_boundary: Optional[str] = Field(default=None, max_length=5000)
    operational_control: Optional[str] = Field(default=None, max_length=5000)
    sources: List[AssessmentEmissionSourceInput] = Field(..., min_length=1)


class AssessmentCompleteResponse(SchemaBase):
    id: int = Field(..., gt=0)
    session_id: int = Field(..., gt=0)
    status: str
    organization_name: Optional[str] = None
    organizational_boundary: Optional[str] = None
    operational_control: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    emission_sources: List[EmissionSourceResponse] = Field(default_factory=list)

    _normalize_timestamps = field_validator("created_at", "updated_at")(_as_utc)


class AssessmentResponse(SchemaBase):
    """Assessment metadata, result and its emission sources."""

    id: int = Field(..., gt=0)
    session_id: int = Field(..., gt=0)
    status: str = Field(..., min_length=1, max_length=50)
    result: Optional[Dict[str, Any]] = None
    organization_name: Optional[str] = None
    organizational_boundary: Optional[str] = None
    operational_control: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    emission_sources: List[EmissionSourceResponse] = Field(default_factory=list)

    _validate_status = field_validator("status")(_validate_non_empty)
    _normalize_timestamps = field_validator("created_at", "updated_at")(_as_utc)


class ChatSource(SchemaBase):
    """Optional file citation metadata returned by File Search."""

    knowledge_file_id: Optional[int] = Field(default=None, ge=1)
    file_id: Optional[str] = None
    filename: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)
    sheet_name: Optional[str] = None
    text: Optional[str] = None
    source_complete: bool = False


class KnowledgeFileResponse(SchemaBase):
    """Public metadata for a locally stored knowledge file."""

    id: int = Field(..., gt=0)
    original_filename: str = Field(..., min_length=1, max_length=255)
    file_type: str = Field(..., min_length=1, max_length=10)
    file_size: int = Field(..., ge=0)
    status: str = Field(..., min_length=1, max_length=20)
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    _validate_filename = field_validator("original_filename")(_validate_non_empty)
    _validate_status = field_validator("status")(_validate_non_empty)
    _normalize_timestamps = field_validator("created_at", "updated_at")(_as_utc)


ChatMessageResponse.model_rebuild()
