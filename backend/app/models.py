from __future__ import annotations

from datetime import date, datetime
from typing import ClassVar, Literal, Optional, Union
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from .country_check import CountryChecked


# Output picture sizes in pixels (square). Every module uses Full HD 1920; smaller sizes stay valid for old saved requests.
ALLOWED_SIZES = (256, 512, 1024, 1080, 1920)
PREVIEW_SIDE = 512
# The light server's largest picture side (light_server.tune); None = no other limit than the sizes above.
MAX_SIDE: int | None = None


def fit_size(request) -> None:
    """Light server only: every checked request is made smaller here, whatever the visitor's text said."""
    if MAX_SIDE is None:
        return
    side = PREVIEW_SIDE if getattr(request, "preview", False) else MAX_SIDE
    request.width, request.height = min(request.width, side), min(request.height, side)
    if getattr(request, "native", False):
        request.native = False


class SearchParams(CountryChecked):
    """Area and date range for a scene search."""

    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    date_from: date
    date_to: date
    max_cloud_cover: float = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def validate_extent(self):
        """Check the box and date range are valid."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Bounding box must satisfy west < east and south < north")
        if self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        if (self.date_to - self.date_from).days > 366:
            raise ValueError("Observation window cannot exceed 366 days")
        if self.east - self.west > 2 or self.north - self.south > 2:
            raise ValueError("Area of interest cannot exceed 2 degrees per axis")
        return self

    @property
    def bbox(self) -> list[float]:
        """Bounding box as [west, south, east, north]."""
        return [self.west, self.south, self.east, self.north]

    @property
    def interval(self) -> str:
        """Date range as an ISO 8601 interval string."""
        return f"{self.date_from.isoformat()}T00:00:00Z/{self.date_to.isoformat()}T23:59:59Z"


class Scene(BaseModel):
    """One satellite scene from a search."""

    id: str = Field(min_length=1)
    datetime: AwareDatetime
    cloud_cover: float = Field(ge=0, le=100)
    bbox: list[float] = Field(min_length=4, max_length=4)
    collection: str = "sentinel-2-l2a"
    # Sentinel-1 orbit track (same track = same viewing angle, needed for fair radar change).
    relative_orbit: Optional[int] = None

    @model_validator(mode="after")
    def validate_bbox(self):
        """Check the scene bounding box is valid."""
        west, south, east, north = self.bbox
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("Scene has invalid geographic bounds")
        return self


class ProcessingSource(BaseModel):
    """A source scene that contributed to a processed raster."""

    # Sentinel Hub tile ids are numbers; backup providers use STAC item ids (text).
    id: Union[int, str]
    datetime: datetime
    data_path: str = Field(min_length=1, max_length=2048)
    cloud_cover: Optional[float] = Field(default=None, ge=0, le=100)


class ProcessingProvenance(BaseModel):
    """Where a processed raster came from."""

    collection: Literal["sentinel-2-l2a", "sentinel-1-grd"]
    time_from: datetime
    time_to: datetime
    mosaicking_order: str
    sources: list[ProcessingSource]
    raster_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    description: str = "Contributing tiles selected per valid pixel; catalogue scene is a search reference."
    # Which imagery provider delivered the raster (see providers.py) and the attribution to show.
    provider: str = "copernicus"
    provider_label: str = "Copernicus Data Space (Sentinel Hub)"
    attribution: Optional[str] = None


class ImageRequest(SearchParams):
    """Request to render or analyse a scene image."""

    width: int = Field(default=1920)
    height: int = Field(default=1920)
    scene_id: Optional[str] = None
    render: Literal["true_color", "ndvi", "ndwi", "ndbi", "ndmi", "mndwi", "bsi"] = "true_color"
    # Pictures only: render at native 10 m resolution (up to 4096 px a side) from the COG archives.
    native: bool = False
    # Pictures only: a quick low-resolution preview (at most 512 px) shown until the Full HD one is ready.
    preview: bool = False

    @model_validator(mode="after")
    def validate_size(self):
        """Only allow supported image sizes."""
        if self.width not in ALLOWED_SIZES or self.height not in ALLOWED_SIZES:
            raise ValueError("width and height must be 256, 512, 1024, 1080 or 1920")
        if self.preview and (self.width > 512 or self.height > 512 or self.native):
            raise ValueError("a preview picture is at most 512 pixels a side")
        fit_size(self)
        return self


class RasterMetadata(BaseModel):
    """Basic facts about an uploaded raster."""

    filename: str
    driver: str
    width: int
    height: int
    band_count: int
    data_types: list[str]
    crs: Optional[str]
    bounds: list[float]
    has_georeferencing: bool
    size_bytes: int


SpectralIndex = Literal["ndvi", "ndwi", "ndbi"]
# Every index an optical question can report (the three above also drive change and maps).
AnalysisIndex = Literal["ndvi", "ndwi", "ndbi", "mndwi", "ndmi", "bsi"]
OpticalQuestionId = Literal[
    "vegetation", "dense_vegetation", "leaf_moisture", "surface_water", "open_water", "built_up", "bare_soil"
]
SarQuestionId = Literal[
    "surface_water",
    "open_water",
    "vegetation",
    "rough_surface",
    "flood_change",
    "forest_loss",
    "new_construction",
    "crop_activity",
    "surface_change",
    "ships",
    "dark_slick",
]


class SpectralAnalysisRequest(ImageRequest):
    """Question about a scene, answered with a spectral index."""

    question: str = Field(min_length=3, max_length=500)
    analysis_index: Optional[SpectralIndex] = None
    # The picked question card; wins over the free-text words and analysis_index.
    question_id: Optional[OpticalQuestionId] = None


class IndexStatistics(BaseModel):
    """Summary statistics for a spectral index."""

    index: AnalysisIndex
    mean: float
    median: float
    p10: float
    p90: float
    target_fraction: float
    valid_fraction: float
    target_threshold: float = 0.10
    units: str = "dimensionless index; fractions among valid pixels"
    valid_pixels: int = 0
    total_pixels: int = 0
    # "above" or "below" target_threshold counts as the measured class.
    target_direction: Literal["above", "below"] = "above"
    target_label: Optional[str] = None
    # Set when the share is measured inside part of the area (e.g. vegetated pixels only).
    region_label: Optional[str] = None
    region_fraction: Optional[float] = None
    secondary_label: Optional[str] = None
    secondary_fraction: Optional[float] = None


class SpectralAnalysisResponse(BaseModel):
    """Answer and statistics for a spectral question."""

    intent: Literal[
        "vegetation", "water", "built_up", "dense_vegetation", "leaf_moisture", "open_water", "bare_soil"
    ]
    question_id: Optional[OpticalQuestionId] = None
    answer: str
    confidence: float
    confidence_kind: str = "data_quality"
    scene: Scene
    provenance: ProcessingProvenance
    statistics: IndexStatistics
    limitations: list[str]


class ChangeRequest(CountryChecked):
    """Request to compare an index between two date ranges."""

    land_only: ClassVar[bool] = True
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    before_from: date
    before_to: date
    after_from: date
    after_to: date
    max_cloud_cover: float = Field(default=30, ge=0, le=100)
    index: SpectralIndex = "ndbi"
    threshold: float = Field(default=0.12, ge=0.01, le=0.5)
    width: int = Field(default=1920)
    height: int = Field(default=1920)

    @model_validator(mode="after")
    def validate_change_request(self):
        """Check the box and both date ranges are valid."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Bounding box must satisfy west < east and south < north")
        if self.east - self.west > 2 or self.north - self.south > 2:
            raise ValueError("Area of interest cannot exceed 2 degrees per axis")
        if self.before_from > self.before_to or self.after_from > self.after_to:
            raise ValueError("Each observation window must have a valid date order")
        if (self.before_to - self.before_from).days > 366 or (self.after_to - self.after_from).days > 366:
            raise ValueError("Each observation window cannot exceed 366 days")
        if self.before_to >= self.after_from:
            raise ValueError("The before period must end before the after period starts")
        if self.width not in ALLOWED_SIZES or self.height not in ALLOWED_SIZES:
            raise ValueError("width and height must be 256, 512, 1024, 1080 or 1920")
        fit_size(self)
        return self

    @property
    def bbox(self) -> list[float]:
        """Bounding box as [west, south, east, north]."""
        return [self.west, self.south, self.east, self.north]

    def search_params(self, period: Literal["before", "after"]) -> SearchParams:
        """Search parameters for the before or after period."""
        return SearchParams(
            west=self.west,
            south=self.south,
            east=self.east,
            north=self.north,
            date_from=self.before_from if period == "before" else self.after_from,
            date_to=self.before_to if period == "before" else self.after_to,
            max_cloud_cover=self.max_cloud_cover,
        )


class ChangeAnalysisResponse(BaseModel):
    """Result of a two-date change comparison."""

    index: SpectralIndex
    answer: str
    confidence: float
    confidence_kind: str = "data_quality"
    before_scene: Scene
    after_scene: Scene
    before_provenance: ProcessingProvenance
    after_provenance: ProcessingProvenance
    mean_before: float
    mean_after: float
    mean_delta: float
    gain_fraction: float
    loss_fraction: float
    stable_fraction: float
    valid_fraction: float
    estimated_gain_km2: float
    estimated_loss_km2: float
    limitations: list[str]


class InfrastructureHistoryRequest(BaseModel):
    """Area and year range for building history."""

    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    year_from: int = Field(default=2017, ge=2008)
    year_to: int = Field(default_factory=lambda: date.today().year, ge=2008)

    @model_validator(mode="after")
    def validate_history_request(self):
        """Check the box and year range are valid."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Bounding box must satisfy west < east and south < north")
        if self.east - self.west > 0.25 or self.north - self.south > 0.25:
            raise ValueError("Infrastructure history is limited to 0.25 degrees per axis")
        if self.year_from > self.year_to:
            raise ValueError("year_from must not be later than year_to")
        if self.year_to > date.today().year:
            raise ValueError(f"year_to cannot be later than this year ({date.today().year})")
        return self

    @property
    def bbox(self) -> list[float]:
        """Bounding box as [west, south, east, north]."""
        return [self.west, self.south, self.east, self.north]


class InfrastructureYear(BaseModel):
    """Building counts for one year."""

    year: int
    building_count: int
    # None in the free (keyless Overpass) mode: Overpass cannot measure polygon area server-side.
    building_area_km2: Optional[float] = None
    road_length_km: float
    shop_count: int
    amenity_count: int


class InfrastructureHistoryResponse(BaseModel):
    """Yearly building history for an area."""

    source: str = "OpenStreetMap history via ohsome API"
    provider_url: str = "https://api.ohsome.org/v1"
    retrieved_at: Optional[str] = None
    attribution: str = "© OpenStreetMap contributors"
    # "ohsome" = full mapping history (needs key); "osm_id_order" = free keyless mode.
    method: str = "ohsome"
    records: list[InfrastructureYear]
    limitations: list[str]
    # Plain-English reading of the numbers (growth, footprint share of the box, likely mapping imports).
    explanation: str = ""
    box_area_km2: Optional[float] = None


class InfrastructureFeaturesRequest(BaseModel):
    """Area to fetch map features for."""

    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)

    @model_validator(mode="after")
    def validate_feature_request(self):
        """Check the box is valid and small enough."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Bounding box must satisfy west < east and south < north")
        if self.east - self.west > 0.04 + 1e-10 or self.north - self.south > 0.04 + 1e-10:
            raise ValueError("Detailed infrastructure is limited to 0.04 degrees per axis")
        return self

    @property
    def bbox(self) -> list[float]:
        """Bounding box as [west, south, east, north]."""
        return [self.west, self.south, self.east, self.north]


class InfrastructureFeaturesResponse(BaseModel):
    """GeoJSON map features for an area."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[dict]
    feature_count: int
    truncated: bool
    attribution: str = "© OpenStreetMap contributors"
    source_updated_at: Optional[str] = None
    provider_url: str = "https://overpass-api.de/api/interpreter"
    retrieved_at: Optional[str] = None
    source_kind: Literal["overpass", "local_extract"] = "overpass"
    source_name: str = "Overpass API"
    source_sha256: Optional[str] = None


class SarAnalysisRequest(ImageRequest):
    """Request to analyse radar backscatter."""

    question: str = Field(default="Is there surface water or a flood signal?", min_length=3, max_length=500)
    analysis_index: Optional[SpectralIndex] = None
    question_id: Optional[SarQuestionId] = None


class SarStatistics(BaseModel):
    """Summary statistics for radar backscatter."""

    mean_vv_db: float
    mean_vh_db: float
    mean_vv_vh_difference_db: float
    low_backscatter_fraction: float
    strong_backscatter_fraction: float
    valid_fraction: float
    # Share of valid pixels matching the asked question, with its plain name.
    target_fraction: Optional[float] = None
    target_label: Optional[str] = None


class SarAnalysisResponse(BaseModel):
    """Answer and statistics for a radar analysis."""

    intent: Literal[
        "surface_water",
        "infrastructure",
        "general_backscatter",
        "open_water",
        "vegetation",
        "radar_change",
        "sea",
    ]
    question_id: Optional[SarQuestionId] = None
    # Two-date questions: the earlier radar picture that was compared with `scene`.
    before_scene: Optional[Scene] = None
    # Findings painted on the radar picture (data URL) and its legend.
    map_png: Optional[str] = None
    map_legend: list[dict] = Field(default_factory=list)
    extra: dict[str, float] = Field(default_factory=dict)
    answer: str
    confidence: float
    confidence_kind: str = "data_quality"
    scene: Scene
    provenance: ProcessingProvenance
    statistics: SarStatistics
    limitations: list[str]


class LandcoverClass(BaseModel):
    """Share of one land-cover class in an image."""

    id: int
    label: str
    # Plain name for people; older saved reports only have the machine label.
    name: Optional[str] = None
    fraction: float
    color: str


class WorldCoverClass(BaseModel):
    """Share of one official ESA WorldCover class in the box."""

    code: int
    name: str
    color: str
    fraction: float


class WorldCoverReference(BaseModel):
    """Official ESA WorldCover 2021 map for the box (the reference answer)."""

    source: str
    source_url: str
    year: int
    official_accuracy: float
    valid_fraction: float
    classes: list[WorldCoverClass]
    # Shares of the four groups our own model uses (other land, built-up, trees and shrubs, water).
    group_fractions: list[float]
    map_png: str
    map_sha256: str
    # Share of pixels where our model's group equals WorldCover's group (measured on this box).
    model_agreement: Optional[float] = None
    note: str = ""


class LandcoverAnalysisResponse(BaseModel):
    """Land-cover classification result."""

    answer: str
    model: str
    model_sha256: str
    model_source: str
    classes: list[LandcoverClass]
    valid_fraction: float
    source_sha256: str
    scene: Optional[Scene] = None
    provenance: Optional[ProcessingProvenance] = None
    raster: Optional[RasterMetadata] = None
    preview_png: str
    mask_png: str
    preview_sha256: str
    mask_sha256: str
    preprocessing: str
    limitations: list[str]
    reference: Optional[WorldCoverReference] = None
