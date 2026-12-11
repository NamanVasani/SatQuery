"""States / provinces per country for the module maps (reuses the crop-atlas ADM1 outlines)."""

from fastapi.testclient import TestClient

from app import country_regions, main


def test_pakistan_has_sindh_with_a_sensible_box():
    body = country_regions.regions("pak")
    assert body["country"] == "Pakistan"
    sindh = next(r for r in body["regions"] if r["name"] in ("Sindh", "Sind"))
    west, south, east, north = sindh["bbox"]
    assert 66 < west < east < 72 and 23 < south < north < 29
    names = [r["name"] for r in body["regions"]]
    assert names == sorted(names)


def test_api_returns_regions_and_rejects_bad_codes():
    client = TestClient(main.app)
    ok = client.get("/api/places/regions/IND")
    assert ok.status_code == 200 and any(r["name"] == "Punjab" for r in ok.json()["regions"])
    assert client.get("/api/places/regions/ZZZ").status_code == 404
    assert client.get("/api/places/regions/IN1").status_code == 404


def test_old_state_names_are_corrected():
    fix = country_regions.fix_name
    assert fix("PAK", "Sind") == "Sindh"
    assert fix("PAK", "NWFP") == fix("PAK", "North-West Frontier") == fix("PAK", "K.P.") == "Khyber Pakhtunkhwa"
    assert fix("IND", "Orissa") == "Odisha"
    assert fix("IND", "Uttaranchal") == "Uttarakhand"
    assert fix("IND", "Pondicherry") == "Puducherry"
    assert fix("BGD", "Chittagong") == "Chattogram"
    assert fix("LKA", "Kŏḷamba") == "Colombo"
    assert fix("UKR", "Kiev") == "Kyiv"
    assert fix("IND", "Gujarat") == "Gujarat"  # unchanged when nothing is known
    assert fix("USA", "Punjab") == "Punjab"


def test_server_lists_use_current_names_without_duplicates():
    pak = [r["name"] for r in country_regions.regions("PAK")["regions"]]
    assert "Sindh" in pak and "Sind" not in pak
    assert {"Khyber Pakhtunkhwa", "Balochistan", "Gilgit-Baltistan", "Islamabad Capital Territory"} <= set(pak)
    assert not {"K.P.", "Baluchistan", "Northern Areas", "F.C.T."} & set(pak)
    lka = [r["name"] for r in country_regions.regions("LKA")["regions"]]
    assert "Colombo" in lka and "Kandy" in lka
    bgd = [r["name"] for r in country_regions.regions("BGD")["regions"]]
    assert "Chattogram" in bgd and "Chittagong" not in bgd
    for iso3 in ("PAK", "IND", "BGD", "LKA", "NPL", "AFG", "PHL", "UKR"):
        names = [r["name"] for r in country_regions.regions(iso3)["regions"]]
        assert len(names) == len(set(names)), iso3


def test_every_old_name_in_the_fix_list_is_gone_from_the_data():
    # Any country whose data still shows an old name from the fix list is a bug.
    for (iso3, old), new in country_regions.NAME_FIXES.items():
        if iso3 == "*" or old == new:
            continue
        names = {r["name"] for r in country_regions.regions(iso3)["regions"]}
        assert old not in names, (iso3, old)
