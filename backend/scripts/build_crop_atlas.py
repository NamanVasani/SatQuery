"""Build the compact "where is this crop grown / where could it grow" data files.

Offline, one-off preprocessing. Not run by the app. Needs rasterio + geopandas
(install them in a throwaway venv). Inputs (download yourself, see
docs/CROP_ATLAS.md):

  --v1         folder with CROPGRIDS v1.08 NetCDF maps (CROPGRIDSv1.08_<crop>.nc, harvested area in ha)
  --cropgrids  folder with CROPGRIDS v2 harvested-area GeoTIFFs (fallback only; 2020_<crop>.tif, km2)
  --gaez       folder with GAEZ v4 files: sxHr_<code>.tif (suitability index, rain-fed, high input,
               1981-2010, all land) and <code>_2010_prd.tif (production 2010, 1000 t)
  --ne-admin1  Natural Earth 10m admin-1 shapefile (all countries, public domain)
  --ind-adm1 / --ind-adm2  geoBoundaries India ADM1 / ADM2 simplified GeoJSON

Output: backend/app/crop_atlas_data/{crops,regions,stats}.json and geo/<ISO3>_<level>.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import rasterize
from shapely.geometry import mapping

# key, label, CROPGRIDS layers (summed), GAEZ suitability code, GAEZ 2010 production code, note
CROPS = [
    ("rice", "Rice (paddy)", ["rice"], "rcw", "rcw", ""),
    ("wheat", "Wheat", ["wheat"], "whe", "whe", ""),
    ("maize", "Maize (makka)", ["maize"], "mze", "mze", ""),
    ("bajra_millets", "Millets: bajra, ragi & small millets", ["millet"], "pml", "mlt",
     "Area data groups bajra, ragi and other small millets together. Suitability uses pearl millet (bajra)."),
    ("jowar", "Jowar (sorghum)", ["sorghum"], "srg", "srg", ""),
    ("barley", "Barley (jau)", ["barley"], "brl", "brl", ""),
    ("sugarcane", "Sugarcane", ["sugarcane"], "suc", "suc", ""),
    ("cotton", "Cotton", ["cotton"], "cot", "cot", ""),
    ("jute", "Jute", ["jute", "jutelikefiber"], None, None, "No free suitability layer for jute, so only 'grown now' is shown."),
    ("mustard", "Mustard / rapeseed (sarson)", ["rapeseed", "mustard"], "rsd", "rsd", ""),
    ("soybean", "Soybean", ["soybean"], "soy", "soy", ""),
    ("groundnut", "Groundnut (moongphali)", ["groundnut"], "grd", "grd", ""),
    ("sunflower", "Sunflower", ["sunflower"], "sfl", "sfl", ""),
    ("sesame", "Sesame (til)", ["sesame"], None, None, "No free suitability layer for sesame, so only 'grown now' is shown."),
    ("chana", "Chana (chickpea / gram)", ["chickpea"], "chk", None, ""),
    ("tur", "Tur / arhar (pigeon pea)", ["pigeonpea"], "pig", None, ""),
    ("moong_urad", "Moong, urad & other dry beans", ["bean"], "cow", None,
     "FAO groups moong and urad under 'beans, dry'. Suitability uses cowpea, the closest crop GAEZ models."),
    ("lentil", "Masoor (lentil)", ["lentil"], None, None, "No free suitability layer for lentil, so only 'grown now' is shown."),
    ("potato", "Potato (aloo)", ["potato"], "wpo", None, ""),
    ("onion", "Onion (pyaz)", ["onion"], "oni", None, ""),
    ("tomato", "Tomato", ["tomato"], "tom", None, ""),
    ("tea", "Tea", ["tea"], "tea", None, ""),
    ("coffee", "Coffee", ["coffee"], "cof", None, ""),
    ("rubber", "Natural rubber", ["rubber"], "rub", None, ""),
    ("coconut", "Coconut", ["coconut"], "con", None, ""),
    ("banana", "Banana", ["banana", "plantain"], "ban", "ban", ""),
    ("mango", "Mango", ["mango"], None, None,
     "Area data groups mango with guava and mangosteen (FAO item). No free suitability layer for mango."),
    ("citrus", "Citrus (orange, lemon, mosambi)", ["orange", "lemonlime", "tangetc", "citrusnes"], "cit", None, ""),
    ("tobacco", "Tobacco", ["tobacco"], "tob", "tob", ""),
    ("cassava", "Cassava (tapioca)", ["cassava"], "csv", None, ""),
    ("cocoa", "Cocoa", ["cocoa"], "coc", None, ""),
    ("oil_palm", "Oil palm", ["oilpalm"], "olp", "olp", ""),
]

# CROPGRIDS v1.08 (the peer-reviewed release) is used for every layer: v2 misplaces several Indian crops
# (tea in Rajasthan, rice without Punjab / West Bengal on top, cotton mostly in Gujarat). v2 is only a
# fallback for layers missing from v1.
SUITABLE_SI = 5500  # GAEZ class "moderately suitable" or better (index 0-10000)
CG_RES, GZ_RES = 0.05, 1 / 12


def cell_area_km2(res, height):
    lat = 90 - (np.arange(height) + 0.5) * res
    return (111.32 * res) ** 2 * np.cos(np.radians(lat))


def label_grid(gdf, res):
    width, height = int(round(360 / res)), int(round(180 / res))
    transform = rasterio.transform.from_origin(-180, 90, res, res)
    shapes = ((mapping(g), i + 1) for i, g in enumerate(gdf.geometry))
    return rasterize(shapes, out_shape=(height, width), transform=transform, fill=0, dtype="int32")


def zonal_sum(labels, values, n):
    v = np.where(np.isfinite(values) & (values > 0), values, 0).astype("float64")
    return np.bincount(labels.ravel(), weights=v.ravel(), minlength=n + 1)[1:]


def read_v1(path):
    """CROPGRIDS v1.08 NetCDF: hectares, south-up rows -> km2, north-up like v2."""
    import netCDF4

    with netCDF4.Dataset(path) as nc:
        a = np.asarray(nc["harvarea"][:].filled(0), dtype="float32") / 100
        if nc["lat"][0] < nc["lat"][-1]:
            a = a[::-1]
    return a


def gzread(path):
    with rasterio.open(path) as src:
        return src.read(1).astype("float32")


def simplify(gdf, tol, digits):
    out = []
    for geom in gdf.geometry.simplify(tol, preserve_topology=True):
        def rnd(c):
            if isinstance(c[0], (list, tuple)):
                return [rnd(x) for x in c]
            return [round(c[0], digits), round(c[1], digits)]
        m = mapping(geom)
        out.append({"type": m["type"], "coordinates": rnd(json.loads(json.dumps(m["coordinates"])))})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cropgrids", type=Path, required=True)
    ap.add_argument("--v1", type=Path, help="folder with CROPGRIDSv1.08_<crop>.nc (main source)")
    ap.add_argument("--v1-crops", default="all", help="comma list of layers read from v1, or 'all'")
    ap.add_argument("--gaez", type=Path, required=True)
    ap.add_argument("--ne-admin1", type=Path, required=True)
    ap.add_argument("--ind-adm1", type=Path, required=True)
    ap.add_argument("--ind-adm2", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "app" / "crop_atlas_data")
    args = ap.parse_args()
    out = args.out
    v1 = None if args.v1_crops == "all" else set(args.v1_crops.split(","))
    (out / "geo").mkdir(parents=True, exist_ok=True)

    ne = gpd.read_file(args.ne_admin1)
    ne = ne[(ne.adm0_a3 != "IND") & ne.geometry.notna()].copy()
    ne["iso3"], ne["country"], ne["rname"] = ne.adm0_a3, ne.admin, ne["name"].fillna(ne.name_en if "name_en" in ne else "")
    ind1 = gpd.read_file(args.ind_adm1)
    ind1["iso3"], ind1["country"], ind1["rname"] = "IND", "India", ind1.shapeName.str.replace(" & ", " and ")
    adm1 = gpd.GeoDataFrame(
        __import__("pandas").concat([ne[["iso3", "country", "rname", "geometry"]], ind1[["iso3", "country", "rname", "geometry"]]],
                                    ignore_index=True), crs="EPSG:4326")
    adm1 = adm1[adm1.rname.fillna("") != ""].reset_index(drop=True)
    ind2 = gpd.read_file(args.ind_adm2).reset_index(drop=True)
    pts = ind2.geometry.representative_point()
    i1 = adm1[adm1.iso3 == "IND"]
    ind2["state"] = [next((r.rname for r in i1.itertuples() if r.geometry.contains(p)), "") for p in pts]
    ind2["rname"] = ind2.shapeName

    levels = {"adm1": adm1, "ind_adm2": ind2}
    grids = {}
    for name, gdf in levels.items():
        grids[name] = {res: label_grid(gdf, res) for res in (CG_RES, GZ_RES)}
        print("rasterized", name, len(gdf))

    ca_cg = cell_area_km2(CG_RES, grids["adm1"][CG_RES].shape[0])[:, None]
    ca_gz = cell_area_km2(GZ_RES, grids["adm1"][GZ_RES].shape[0])[:, None]

    stats = {}
    for name, gdf in levels.items():
        n = len(gdf)
        lab_gz = grids[name][GZ_RES]
        stats[name] = {"land_km2": zonal_sum(lab_gz, np.broadcast_to(ca_gz, lab_gz.shape), n)}

    suit_cache = {}
    for key, label, layers, scode, pcode, _ in CROPS:
        area = None
        for layer in layers:
            path = args.cropgrids / f"2020_{layer}.tif"
            v1_path = args.v1 / f"CROPGRIDSv1.08_{layer}.nc" if args.v1 else None
            if (v1 is None or layer in v1) and v1_path and v1_path.exists():
                a = read_v1(v1_path)
                area = a if area is None else np.nansum([area, a], axis=0)
            elif path.exists():
                a = gzread(path)
                area = a if area is None else np.nansum([area, a], axis=0)
        suit = gzread(args.gaez / f"sxHr_{scode}.tif") if scode else None
        prod = gzread(args.gaez / f"{pcode}_2010_prd.tif") if pcode else None
        for name in levels:
            n = len(levels[name])
            s = stats[name]
            s[f"{key}:area_km2"] = zonal_sum(grids[name][CG_RES], area, n)
            if suit is not None:
                ok = (suit >= SUITABLE_SI).astype("float32") * ca_gz
                s[f"{key}:suit_km2"] = zonal_sum(grids[name][GZ_RES], ok, n)
            if prod is not None:
                s[f"{key}:prod_kt"] = zonal_sum(grids[name][GZ_RES], prod, n)
        print("crop", key, "India area km2", round(float(stats["adm1"][f"{key}:area_km2"][adm1.iso3.values == "IND"].sum())))
    del suit_cache

    # ---------------- write compact files
    crops = [{"key": k, "label": lab, "has_suitability": bool(sc), "has_production": bool(pc), "note": note}
             for k, lab, _, sc, pc, note in CROPS]
    (out / "crops.json").write_text(json.dumps(crops, ensure_ascii=False, indent=1))

    regions = {"adm1": {}, "ind_adm2": []}
    for i, r in adm1.iterrows():
        c = r.geometry.representative_point()
        regions["adm1"].setdefault(r.iso3, {"country": r.country, "regions": []})["regions"].append(
            [i, r.rname, round(c.y, 3), round(c.x, 3), round(float(stats["adm1"]["land_km2"][i]))])
    for i, r in ind2.iterrows():
        c = r.geometry.representative_point()
        regions["ind_adm2"].append([i, r.rname, r.state, round(c.y, 3), round(c.x, 3), round(float(stats["ind_adm2"]["land_km2"][i]))])
    (out / "regions.json").write_text(json.dumps(regions, ensure_ascii=False, separators=(",", ":")))

    # stats: {level: {crop: {region_id: [area_ha, suit_km2|null, prod_t|null]}}} (only non-empty rows)
    packed = {}
    for name, gdf in levels.items():
        s = stats[name]
        packed[name] = {}
        for key, _, _, sc, pc, _ in CROPS:
            rows = {}
            for i in range(len(gdf)):
                a = float(s[f"{key}:area_km2"][i]) * 100
                su = float(s[f"{key}:suit_km2"][i]) if sc else None
                p = float(s[f"{key}:prod_kt"][i]) * 1000 if pc else None
                if a >= 10 or (su or 0) >= 1:
                    rows[str(i)] = [round(a), None if su is None else round(su), None if p is None else round(p)]
            packed[name][key] = rows
    (out / "stats.json").write_text(json.dumps(packed, separators=(",", ":")))

    for iso3, part in adm1.groupby("iso3"):
        geoms = simplify(part, 0.03 if iso3 != "IND" else 0.01, 3)
        feats = [{"id": int(i), "g": g} for i, g in zip(part.index, geoms)]
        (out / "geo" / f"{iso3}_adm1.json").write_text(json.dumps(feats, separators=(",", ":")))
    geoms = simplify(ind2, 0.01, 3)
    (out / "geo" / "IND_adm2.json").write_text(
        json.dumps([{"id": int(i), "g": g} for i, g in zip(ind2.index, geoms)], separators=(",", ":")))
    print("done", out)


if __name__ == "__main__":
    main()
