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

export type QuestionCard<Id extends string> = {
  id: Id;
  label: string;
  description: string;
};

export const OPTICAL_QUESTIONS: ReadonlyArray<QuestionCard<OpticalQuestionId>> = [
  { id: 'vegetation', label: 'How much of this area is covered by vegetation?', description: 'Share of green plants: crops, trees, grass (NDVI above 0.3).' },
  { id: 'dense_vegetation', label: 'How much vegetation is dense, and how much is sparse?', description: 'Thick canopy (NDVI above 0.6) versus thin or patchy plants (0.2 to 0.6).' },
  { id: 'leaf_moisture', label: 'How much of the vegetation has low leaf moisture?', description: 'Dry or moisture-stressed plants among the vegetation (NDMI below 0).' },
  { id: 'surface_water', label: 'How much of this area is covered by surface water?', description: 'Rivers, lakes and ponds from green and near-infrared light (NDWI above 0.2).' },
  { id: 'open_water', label: 'How much open water is there (fewer false hits on roofs)?', description: 'Water from green and short-wave infrared light, better in towns (MNDWI above 0).' },
  { id: 'built_up', label: 'How much of this area is built-up (buildings, roads, paved ground)?', description: 'Concrete, roofs and paved ground (NDBI above 0.1).' },
  { id: 'bare_soil', label: 'How much of this area is bare soil or dry open ground?', description: 'Exposed earth with almost no plants (BSI above 0.1, NDVI below 0.2).' },
];

export const SAR_QUESTIONS: ReadonlyArray<QuestionCard<SarQuestionId>> = [
  { id: 'surface_water', label: 'Is there surface water or a flood signal?', description: 'Very dark radar: water, but also smooth roads and wet sand (VV below -17 dB).' },
  { id: 'open_water', label: 'How much calm open water is there?', description: 'Dark in both radar channels: a stricter water reading (VV below -17, VH below -24 dB).' },
  { id: 'vegetation', label: 'How much of this area gives a vegetation-like radar signal?', description: 'Signal from leaves and stems: crops, scrub, trees (VH -18 to -12 dB, VV below -6 dB).' },
  { id: 'rough_surface', label: 'How much of this area has rough surfaces (buildings, rocks, rough ground)?', description: 'Bright radar: buildings, rocks, rough ground, some tree canopy (VV above -8 dB).' },
  { id: 'flood_change', label: 'How did the water / flood extent change between my dates?', description: 'Compares radar near your From and To dates: newly dark (flooded) and no-longer-dark ground (VV change 3 dB+).' },
  { id: 'forest_loss', label: 'Was forest or tall vegetation cleared between my dates?', description: 'Forest-like radar (VH above -16 dB) that dropped by 3 dB or more.' },
  { id: 'new_construction', label: 'Is there new construction between my dates?', description: 'Ground that became much brighter (VV up 5 dB+, now very bright): new walls, roofs, metal.' },
  { id: 'crop_activity', label: 'Where did crops grow or get harvested between my dates?', description: 'Field-like radar with VH up (growth) or down (harvest, ploughing) by 3 dB or more.' },
  { id: 'surface_change', label: 'Where did the ground surface change (landslide, earthworks)?', description: 'Land whose VV changed by 3 dB or more between your From and To dates; rain can do this too.' },
  { id: 'ships', label: 'How many ships or boats are on the water?', description: 'Bright points on dark sea (VV above -8 dB and 10 dB brighter than the water around). Needs a coast, port or lake.' },
  { id: 'dark_slick', label: 'Are there oil-slick-like calm patches at sea?', description: 'Patches 4 dB+ darker than windy sea around them. A lead to check, never proof of oil.' },
];

// Map layer for an optical index (every optical question has one).
export const HIGHLIGHT_INDEXES = ['ndvi', 'ndwi', 'ndbi', 'ndmi', 'mndwi', 'bsi'] as const;
export type HighlightIndex = (typeof HIGHLIGHT_INDEXES)[number];
export const isHighlightIndex = (index: string): index is HighlightIndex =>
  (HIGHLIGHT_INDEXES as readonly string[]).includes(index);
