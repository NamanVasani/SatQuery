import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /floods/radar.
export default function RadarRedirect() {
  redirect("/floods/radar");
}
