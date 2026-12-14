import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /ask/places.
export default function PlanetRedirect() {
  redirect("/ask/places");
}
