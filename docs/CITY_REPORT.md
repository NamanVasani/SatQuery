# City report card

Pick any city in the world and two years. The page and the PDF show built-up land, trees, water,
farmland, green plants, summer ground heat, night lights and river-flood risk, a score out of 100,
"What this means", plain notes ("Dubai grew mostly towards the south-east … on former bare ground")
and "How reliable is it?". **It does not use the Copernicus quota.** Rewritten 16 Dec 2026
(quality round 6); accuracy and fact checks: [MODEL_ACCURACY.md](MODEL_ACCURACY.md), section 3d.

## Data sources (all free, worldwide)

| Part | Source | Years | Licence |
|---|---|---|---|
| Built-up land, trees, water, farmland, "where it grew", lakes | Esri / Impact Observatory 10 m Annual Land Use Land Cover v2 (`io-lulc-annual-v02`, Sentinel-2), Microsoft Planetary Computer | 2017–2023 | CC BY 4.0 |
| Pictures, green plants, summer ground heat | Landsat Collection 2 Level-2 (USGS), Planetary Computer | 1985 → now | public domain |
| Night lights | the Night lights page's own measurement (`nightlights.change_between`, NASA Black Marble) | 2012 → newest | NASA open data |
| River-flood risk | the Floods page's own worldwide model (`flood_risk.analyze_area`) | — | see MODEL_ACCURACY.md 2a |

Because night lights and flood risk call the very same functions as their own pages, the numbers
agree with those pages for the same box. Land types differ on purpose: the Land page runs our own
model on one recent Sentinel-2 picture; the City report needs the *same* map maker in both years,
so it uses the yearly Esri map (it counts gardens between houses as built-up, so its built-up share
is higher than ESA WorldCover's; changes between years are the reliable part).

When an asked year is outside 2017–2023, the land part uses the nearest map year and says so
("Built-up land … compare 2017 with 2023 …"). When both years fall outside on the same side
(e.g. 2024 and 2025), the land part is left out with a plain note.

## Method

* **Same weeks every year.** The target month is the driest month of the hot season at that place
  (WorldClim usual rain): e.g. Delhi May (before the monsoon), Lagos March. Up to 3 least-cloudy
  Landsat pictures within ±40 days of the 15th of that month are read for each year; when together
  they show under 80 % of the city clear, the whole hot season is added, then (under 60 %) the
  whole year. At most 6 more pictures are read.
* **Merging.** Clouds are removed with QA_PIXEL (fill, dilated cloud, cirrus, cloud, shadow, snow,
  high cloud/cirrus confidence) plus a "bright white" test (blue reflectance > 0.2 and red < 1.15 ×
  blue; desert sand is redder and stays). The pixel value is the middle (median) of the clear pictures.
* Only ground clear in **both** years is compared. Green plants = NDVI > 0.4. Summer ground heat =
  median surface temperature (ST band, values outside −40…75 °C dropped).
* Grid: 30 m pixels up to ~20 km boxes, at most 560 pixels on the long side (boxes over ~34 km read
  Landsat's half-size copy: 4× fewer bytes). Pictures are drawn with true proportions, longest side
  1920 px (Full HD).
* Growth direction = compass direction of new built-up pixels from the box centre; "what it was
  before" = land type of those pixels in the earlier map year. Lakes count when at least 0.2 km².
* All parts run at the same time. Merged pictures and land maps are cached on disk
  (`backend/data/cache/city_report/`), finished reports in memory (the PDF is instant).

## Score

`50 + 1.5 × trees change + 0.3 × green plants change + 1 × water change (±5) − 0.5 × built-up change
− 0.5 × heat change (±5 °C) + 0.05 × night-light change (±100 %)`, kept within 0–100. Green plants and
heat count little because one wet or hot summer moves them (Delhi May 2023 was very wet). Sample
night lights (no NASA token) never move the score. Grades: A ≥ 70, B ≥ 55, C ≥ 45, D ≥ 30, else E.

## API

* `POST /api/cityreport/start` → `{job}`; `GET /api/cityreport/job/{job}` → `{status, done[], timings, report|error}`
  (the page shows real progress from `done`).
* `POST /api/cityreport/build` (waits for the whole report), `POST /api/cityreport/pdf` (from the cached report).
* Body: `{bbox: [w, s, e, n], city, country, year_a, year_b}`; box under 0.6° (~65 km) a side; years 1985 → this year, different.
