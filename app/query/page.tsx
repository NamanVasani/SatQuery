import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /ask.
export default function QueryRedirect() {
  redirect("/ask");
}
