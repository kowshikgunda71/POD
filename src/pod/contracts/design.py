from pydantic import BaseModel
from datetime import datetime
from typing import Any


class Canvas(BaseModel):
    width: int
    height: int
    dpi: int = 300
    background: str = "#ffffff"


class Layer(BaseModel):
    layer_type: str  # "text" | "image" | "shape"
    order: int
    properties: dict[str, Any]


class SpecMetadata(BaseModel):
    title: str
    tags: list[str] = []
    content_hash: str
    created_at: datetime
    created_by: str


class DesignSpec(BaseModel):
    design_spec_id: str
    concept_id: str
    store_id: str
    spec_version: int = 1
    canvas: Canvas
    layers: list[Layer]
    brand_kit_ref: str | None = None
    metadata: SpecMetadata
