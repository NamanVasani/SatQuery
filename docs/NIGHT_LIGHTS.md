# Night lights (NASA Black Marble)

The **Night lights** page shows how bright an area is at night, year by year (and
month by month if you tick the box). It never uses the Copernicus quota.

## Data source

| Product | What | Licence |
|---|---|---|
| NASA Black Marble **VNP46A4** (Collection 2) | yearly night-light composite, 15 arc-seconds (~460 m) | NASA open data, free, no restrictions (please credit NASA) |
| NASA Black Marble **VNP46A3** (Collection 2) | monthly composite, same grid | same |

Files come from NASA LAADS DAAC (`ladsweb.modaps.eosdis.nasa.gov/archive/allData/5200/`).
The layer used is `AllAngle_Composite_Snow_Free` (nW/cm²/sr), which NASA has already
corrected for moonlight, atmosphere, stray light and clouds, with snow removed.

## Setting up the free NASA token (5 minutes, ₹0)

1. Make a free account at <https://urs.earthdata.nasa.gov/users/new>.
2. Sign in, open **Generate Token** (<https://urs.earthdata.nasa.gov/profile> → *Generate Token*), click *Generate Token* and copy it.
3. Add one line to `backend/API_KEY.env` (this file is never committed):
   ```
   NASA_EARTHDATA_TOKEN=paste-the-token-here
   ```
4. Restart the backend. The yellow "Sample mode" banner disappears.

Tokens expire after about 60 days; when NASA refuses it, the page says so — make a new one.

### Without a token: sample mode

With no token (or `NIGHTLIGHTS_SAMPLE=1`), the page shows **made-up sample data**
so you can see how it works. Every screen and summary says "SAMPLE DATA". Never
quote those numbers.

## How it works

1. The area (max 2° × 2°) is mapped to Black Marble tiles (10° × 10°, `hXXvYY`).
2. Each needed tile is downloaded once (about 100 MB per year) into
   `backend/data/cache/nightlights/tiles/`. Old tiles are deleted when the cache passes
   `NIGHTLIGHTS_CACHE_GB` (default 4). The small cut-out for each area is cached too, so
   repeat runs are instant and make no network calls.
3. Fill values and "no retrieval" quality pixels are dropped; values are scaled by the file's `scale_factor`.

## Formulas

* **Average brightness** = mean radiance of valid pixels (nW/cm²/sr).
* **% change** = (last year − first year) / first year × 100.
* **Brightest / darkest parts**: the area is split into a 4 × 4 grid; each part's mean is ranked and named by position (north-west, centre, …).
* **Blackout**: a period whose average is **≥ 30 % below the median of the 3 periods before it** (2 for yearly data). "Recovered by" = first later period back to ≥ 90 % of that median.

## Caveats (also shown on the page)

Night lights are **not GDP**; ~460 m pixels; gas flares/fires/boats add light; LED
street lights look dimmer to the sensor; cloudy months can have gaps.
