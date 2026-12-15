# Crop atlas: where is a crop grown, and where could it grow?

Open **Farms & crops → Where a crop grows**. Pick a crop and any country and press **Analyse**. The map colours
every state / province (and, for India, every district, the only country with free district statistics here):

- **Green - grown now**: the region has at least 1,000 ha of the crop and either at least 1% of the country's
  total (0.2% for districts) or at least 1% of its own land under the crop.
- **Orange - suitable, little grown today**: not "grown now", but at least 15% of its land is rated
  *moderately suitable or better* (GAEZ suitability index >= 5500 of 10000) for the crop without irrigation (regions smaller than 300 km2, such as Chandigarh, are skipped).
- **White - little or none**.

Green circles mark the biggest growing regions (size = area). Tables list states and districts with area,
share, production (where available), and the suitable-but-not-grown places. Everything is pre-computed: no
satellite quota and no paid API is used.

**Detailed 5.5 km map, every country (since the Farms quality round, Dec 2026).** Below the region map, a Full HD
picture shows where the crop grows on CROPGRIDS' own 0.05° squares (about 5.5 km), cut to the country's farmland.
The grids are stored once for the whole world in `backend/app/crop_atlas_data/fine/<crop>.npz` (one byte per square,
log scale 0.1–100 ha/km², about 16 MB for all crops) and built by `backend/scripts/build_crop_atlas_world.py`.

**Worldwide crop list.** Names are plain worldwide English (the old list used Indian names such as *makka*, *aloo*,
*sarson*). Eight crops that matter outside India were added: grapes, olives, apples, oats, rye, sugar beet, sweet
potato and yam (CROPGRIDS area only: no free suitability layer for them). The country list is A–Z (no country is put
first) and leaves out places with no crops at all (Antarctica, uninhabited islands, military bases).

Which crop grows in one field is a separate page: **Farms & crops → Which crop** (worldwide crop map, see
`docs/MODEL_ACCURACY.md`).

## Data sources, years and licences

| What | Source | Year | Licence |
|---|---|---|---|
| Grown now (harvested area, 0.05 deg grid) | CROPGRIDS v1.08, Tang et al., *Scientific Data* 2024 ([figshare 22491997](https://doi.org/10.6084/m9.figshare.22491997)) | about 2020 | CC BY 4.0 |
| Suitable | FAO / IIASA GAEZ v4, suitability index, rain-fed, high input, all land, CRU-TS 1981-2010 climate (`res05/CRUTS32/Hist/8110H/sxHr_<crop>.tif`) | 1981-2010 | CC BY-NC-SA 3.0 IGO (**non-commercial**) |
| Production (some crops) | FAO / IIASA GAEZ v4 actual production 2010 (`res06/T/2010/<crop>_2010_prd.tif`, based on MapSPAM 2010) | 2010 | CC BY-NC-SA 3.0 IGO (**non-commercial**) |
| India states | geoBoundaries IND ADM1 (DataMeet) | 2011 + current states | CC BY 2.5 IN |
| India districts (735) | geoBoundaries IND ADM2 (Pathways / lgdirectory.gov.in) | 2021 | ODbL 1.0 |
| Other countries' states / provinces | Natural Earth 10m admin-1 v5 | - | Public domain |

**Licence warning (honest):** the GAEZ layers are non-commercial. If SatQuery is ever sold, the "suitable" and
"production" parts must be replaced (for example by a transparent climate rule model on WorldClim/CHELSA) or
licensed from FAO. The "grown now" part (CROPGRIDS, CC BY 4.0) and boundaries are fine commercially with attribution.

MapSPAM 2020 would have been a newer single source, but its download needs a personal guestbook form, so we did
not use it.

## Crop list and how each maps to the data

33 crops. Some notes the app also shows next to the dropdown:

- **Millets**: CROPGRIDS groups bajra, ragi and small millets into "millet"; suitability uses pearl millet (bajra).
- **Moong / urad**: FAO groups them under "beans, dry"; suitability uses cowpea (closest Vigna crop GAEZ models).
- **Mango**: FAO item includes guava and mangosteen. No free suitability layer.
- **Jute, sesame, lentil (masoor), mango**: no GAEZ suitability layer, so only "grown now" is shown.
- **Why v1.08 and not CROPGRIDS v2 (2025)?** We tried v2 first. For India it puts tea in Rajasthan and
  Maharashtra (Assam almost empty), rice without West Bengal / Punjab near the top and most cotton in Gujarat.
  v1.08 matches the known pattern (rice: West Bengal, UP, Odisha; cotton: Maharashtra, Gujarat, Telangana;
  tea: Assam, West Bengal, Tamil Nadu, Kerala), so v1.08 is used for every crop.
- **Chilli** was dropped: the CROPGRIDS layer covers only green chillies (under 10,000 ha for India), which would
  mislead.

## Honest limits

- District numbers are modelled estimates (the global maps spread official state / national totals over the
  grid), not field counts. Use them to see the pattern, not as official statistics.
- No village-level data in free global sources. Lists are by state / province (districts for India); the 5.5 km
  map shows finer detail for every country.
- "Suitable" is rain-fed. Irrigated crops (rice, sugarcane, wheat in Punjab) also grow where it says not suitable.
- Area is about 2020 but production is 2010, so the two columns are from different years.
- Boundaries are simplified (about 1 km for India, about 3 km elsewhere) and are not a legal depiction of borders.
- Outside India the lists stop at states / provinces (no free district statistics); the 5.5 km map covers every country.

## Rebuild the data

```bash
python -m venv /tmp/atlas-venv && /tmp/atlas-venv/bin/pip install rasterio geopandas netCDF4 numpy
# download the inputs listed above into one folder, then:
/tmp/atlas-venv/bin/python backend/scripts/build_crop_atlas.py --v1 <CROPGRIDSv1.08_NC_maps folder> --cropgrids <CROPGRIDS v2 CG-HA folder> \
  --gaez <gaez folder> --ne-admin1 <ne_10m_admin_1_states_provinces.shp> \
  --ind-adm1 geoBoundaries-IND-ADM1_simplified.geojson --ind-adm2 geoBoundaries-IND-ADM2_simplified.geojson
```

Output: `backend/app/crop_atlas_data/` (about 6.6 MB: `crops.json`, `regions.json`, `stats.json`, `geo/*.json`).
