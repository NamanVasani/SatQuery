"use client";
// Consent gate for public street-map providers plus the infrastructure overlay toggle.
import { useState } from "react";

const MAP_ACCESS_NOTICE =
  "Street maps use public OpenStreetMap tiles. At close zoom, details use an installed, dated local OSM extract where covered; elsewhere they use Overpass (FOSSGIS, with Private.coffee as a backup). The visible map area is sent to public tile services and, outside local coverage, these detail providers. No account, question, uploaded file, or satellite credential is sent. Continue?";

export function useMapAccess() {
  const [mapAccessApproved, setMapAccessApproved] = useState(false);
  const [showInfrastructure, setShowInfrastructure] = useState(false);
  const [infrastructureRetry, setInfrastructureRetry] = useState(0);
  const [infrastructureStatus, setInfrastructureStatus] = useState(
    "Off — no street-scale location request is sent",
  );

  const approveMapAccess = () => {
    if (mapAccessApproved) return true;
    const approved = window.confirm(MAP_ACCESS_NOTICE);
    if (approved) {
      setMapAccessApproved(true);
      setShowInfrastructure(true);
    }
    return approved;
  };

  const toggleInfrastructure = () => {
    if (showInfrastructure) setShowInfrastructure(false);
    else if (approveMapAccess()) setShowInfrastructure(true);
  };

  return {
    mapAccessApproved,
    showInfrastructure,
    infrastructureRetry,
    setInfrastructureRetry,
    infrastructureStatus,
    setInfrastructureStatus,
    approveMapAccess,
    toggleInfrastructure,
  };
}
