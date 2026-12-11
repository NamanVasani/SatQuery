# City growth report card

Pick a city and two years (default: 5 years apart). The page and PDF show greenery,
built-up land, water, summer ground heat and night lights for both years, a score
out of 100 and plain notes ("city grew towards the east", "2 lakes or ponds shrank").
**It does not use the Copernicus quota.**

## Data sources

| Metric | Source | Licence |
|---|---|---|
| Greenery, built-up, water, true-colour pictures | Landsat Collection 2 Level-2 surface reflectance (USGS), read from Microsoft Planetary Computer | USGS Landsat data are public domain; Planetary Computer access is free, no account (an anonymous read token is fetched automatically) |
| Summer ground heat | Landsat Collection 2 Level-2 surface temperature band (ST_B10 / ST_B6) | public domain |
| Night lights | NASA Black Marble VNP46A4 (see NIGHT_LIGHTS.md) | NASA open data |

Landsat 8/9 is used from 2013; Landsat 5/7 before (Landsat 7 stripes are masked as no-data).
Only a small, downsampled window of each scene is read (max 400 px), and each
(area, year) result is cached in `backend/data/cache/city_report/`.

## Method

* One least-cloudy summer scene per year (cloud cover < 30 %, and ≥ 50 % of the city itself clear). The later year first looks within ~40 days of the earlier scene's month so both compare the same season; if the two dates are still more than 21 days apart in the season, the report warns.
  Summer = March–May for 0–23.5° N (pre-monsoon), May–August further north,
  September–November for 0–23.5° S, December–February further south.
* Cloud, cloud shadow and fill pixels are removed with the Landsat QA_PIXEL band.
* NDVI = (NIR − Red)/(NIR + Red); MNDWI = (Green − SWIR1)/(Green + SWIR1); NDBI = (SWIR1 − NIR)/(SWIR1 + NIR).
* **Water** = MNDWI > 0 and NDVI < 0.4; **Greenery** = NDVI > 0.4 (dry scrub in Landsat surface reflectance is often ~0.3); **Built-up** = NDBI > 0 and NDVI < 0.2.
  Percentages are of cloud-free pixels.
* **Summer heat** = mean surface temperature (DN × 0.00341802 + 149 − 273.15 °C) of clear pixels.
* **Growth direction** = compass direction of the centre of newly built-up pixels from the city centre.
* **Lakes**: water patches (≥ 12 pixels) in the earlier year that kept < 70 % of their area "shrank", < 20 % "almost disappeared".

## Score (out of 100)

```
score = 50
      + 2   × greenery change (% points)
      + 1.5 × water change (% points)
      − 0.5 × built-up change (% points)
      − 4   × summer heat change (°C, limited to ±5)
      + 0.1 × night-light change (%, limited to ±100)
clamped to 0–100.  Grade: A ≥ 70, B ≥ 55, C ≥ 45, D ≥ 30, else E.
```
50 means "about the same". A missing metric counts as no change.

## Caveats

One picture per year (a wet/dry year changes greenery and water); bare soil can look
built-up; surface temperature is ground/roof heat, not air; night lights are not GDP.
