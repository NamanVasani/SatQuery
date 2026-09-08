from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, Field, model_validator

class SearchParams(BaseModel):
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    date_from: date
    date_to: date
    max_cloud_cover: float = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def validate_extent(self):
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Bounding box must satisfy west < east and south < north")
        if self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        return self

    @property
    def bbox(self) -> list[float]: return [self.west, self.south, self.east, self.north]
    @property
    def interval(self) -> str: return f"{self.date_from.isoformat()}T00:00:00Z/{self.date_to.isoformat()}T23:59:59Z"

class Scene(BaseModel):
    id: str
    datetime: datetime
    cloud_cover: float
    bbox: list[float]
    collection: str = "sentinel-2-l2a"

class ImageRequest(SearchParams):
    width: int = Field(default=512)
    height: int = Field(default=512)
    scene_id: Optional[str] = None

    @model_validator(mode="after")
    def validate_size(self):
        if self.width not in (512, 1024) or self.height not in (512, 1024):
            raise ValueError("width and height must be 512 or 1024")
        return self
