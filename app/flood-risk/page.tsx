import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /floods/risk.
export default function FloodRiskRedirect() {
  redirect("/floods/risk");
}
