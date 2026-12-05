"use client";
// Loads the bundled country/state/city lists once (and again on retry).
import { useEffect, useState } from "react";
import type { AreaCity, AreaState } from "@/lib/area-description";
import { areaCities as toAreaCities, cityOptions, countryOptions, stateOptions } from "@/lib/satquery/gazetteer";
import type { GazetteerFeature, PlaceOption } from "@/lib/satquery/types";

type Collection = { features: GazetteerFeature[] };

async function loadCollection(path: string): Promise<Collection> {
  const response = await fetch(path, { signal: AbortSignal.timeout(15_000) });
  if (!response.ok) throw new Error("Location data is unavailable");
  const data = await response.json();
  if (!data || typeof data !== "object" || !("features" in data) || !Array.isArray(data.features))
    throw new Error("Location data is invalid");
  return data as Collection;
}

export function usePlaceCatalog() {
  const [placeOptions, setPlaceOptions] = useState<PlaceOption[]>([]);
  const [areaCities, setAreaCities] = useState<AreaCity[]>([]);
  const [areaStates, setAreaStates] = useState<AreaState[]>([]);
  const [locationDataError, setLocationDataError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.allSettled([
      loadCollection("/data/countries.geojson"),
      loadCollection("/data/states.geojson"),
      loadCollection("/data/cities.geojson"),
    ])
      .then((results) => {
        if (!active) return;
        const [countries, states, cities] = results.map((result) =>
          result.status === "fulfilled" ? result.value : { features: [] },
        );
        setLocationDataError(
          results.some((result) => result.status === "rejected")
            ? "Some location lists could not load. Available locations can still be selected. Retry to load the rest."
            : "",
        );
        setPlaceOptions([...countryOptions(countries), ...stateOptions(states), ...cityOptions(cities)]);
        setAreaStates((states as unknown as { features: AreaState[] }).features);
        setAreaCities(toAreaCities(cities));
      })
      .catch(() => {
        if (active) setLocationDataError("Location data could not load. Retry to recover place search.");
      });
    return () => {
      active = false;
    };
  }, [retry]);

  return {
    placeOptions,
    areaCities,
    areaStates,
    locationDataError,
    retryLocations: () => setRetry((value) => value + 1),
  };
}
