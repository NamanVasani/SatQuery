import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /land.
export default function AnalysisRedirect() {
  redirect("/land");
}
