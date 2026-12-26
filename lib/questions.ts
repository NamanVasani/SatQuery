// The questions Optical Analysis and SAR Radar can really answer (the backend
// refuses anything else). `index` is the matching map layer for the original
// three optical questions; the newer ones show the natural-colour image only.
export type OpticalQuestionId =
  | 'vegetation'
  | 'dense_vegetation'
  | 'leaf_moisture'
  | 'surface_water'
  | 'open_water'
  | 'built_up'
  | 'bare_soil';
export type SarQuestionId =
  | 'surface_water'
  | 'open_water'
  | 'vegetation'
  | 'rough_surface'
  | 'flood_change'
  | 'forest_loss'
  | 'new_construction'
  | 'crop_activity'
  | 'surface_change'
  | 'ships'
  | 'dark_slick';

// Radar questions that compare a picture near FROM with one near TO (dates 24+ days apart).
export const SAR_TWO_DATE: ReadonlyArray<SarQuestionId> = ['flood_change', 'forest_loss', 'new_construction', 'crop_activity', 'surface_change'];

// Radar questions about the sea: the square may be placed on the water near the country.
export const SAR_SEA: ReadonlyArray<SarQuestionId> = ['ships', 'dark_slick'];

export type QuestionCard<Id extends string> = {
  id: Id;
  label: string;
  description: string;
};

export const OPTICAL_QUESTIONS: ReadonlyArray<QuestionCard<OpticalQuestionId>> = [
  { id: 'vegetation', label: 'How much of this area is covered by vegetation?', description: 'Share of green plants: crops, trees, grass.' },
  { id: 'dense_vegetation', label: 'How much vegetation is dense, and how much is sparse?', description: 'Thick canopy versus thin or patchy plants.' },
  { id: 'leaf_moisture', label: 'How much of the vegetation has low leaf moisture?', description: 'Dry or moisture-stressed plants among the vegetation.' },
  { id: 'surface_water', label: 'How much of this area is covered by surface water?', description: 'Rivers, lakes and ponds.' },
  { id: 'open_water', label: 'How much open water is there (fewer false hits on roofs)?', description: 'Open water, more reliable in towns.' },
  { id: 'built_up', label: 'How much of this area is built-up (buildings, roads, paved ground)?', description: 'Concrete, roofs and paved ground.' },
  { id: 'bare_soil', label: 'How much of this area is bare soil or dry open ground?', description: 'Exposed earth with almost no plants.' },
];

export const SAR_QUESTIONS: ReadonlyArray<QuestionCard<SarQuestionId>> = [
  { id: 'surface_water', label: 'Is there surface water or a flood signal?', description: 'Very dark radar: water, but also smooth roads and wet sand.' },
  { id: 'open_water', label: 'How much calm open water is there?', description: 'A stricter water reading.' },
  { id: 'vegetation', label: 'How much of this area gives a vegetation-like radar signal?', description: 'Signal from leaves and stems: crops, scrub, trees.' },
  { id: 'rough_surface', label: 'How much of this area has rough surfaces (buildings, rocks, rough ground)?', description: 'Bright radar: buildings, rocks, rough ground, some tree canopy.' },
  { id: 'flood_change', label: 'How did the water / flood extent change between my dates?', description: 'Compares radar near your From and To dates: newly flooded and dried-out ground.' },
  { id: 'forest_loss', label: 'Was forest or tall vegetation cleared between my dates?', description: 'Forest that lost a lot of its radar signal.' },
  { id: 'new_construction', label: 'Is there new construction between my dates?', description: 'Ground that became much brighter to radar: new walls, roofs, metal.' },
  { id: 'crop_activity', label: 'Where did crops grow or get harvested between my dates?', description: 'Fields where plants grew, or were harvested or ploughed.' },
  { id: 'surface_change', label: 'Where did the ground surface change (landslide, earthworks)?', description: 'Land that changed clearly between your From and To dates; rain can do this too.' },
  { id: 'ships', label: 'How many ships or boats are on the water?', description: 'Bright points on dark water. Needs a coast, port or lake.' },
  { id: 'dark_slick', label: 'Are there oil-slick-like calm patches at sea?', description: 'Patches much calmer than the sea around them. A lead to check, never proof of oil.' },
];

// Map layer for an optical index (every optical question has one).
export const HIGHLIGHT_INDEXES = ['ndvi', 'ndwi', 'ndbi', 'ndmi', 'mndwi', 'bsi'] as const;
export type HighlightIndex = (typeof HIGHLIGHT_INDEXES)[number];
export const isHighlightIndex = (index: string): index is HighlightIndex =>
  (HIGHLIGHT_INDEXES as readonly string[]).includes(index);
