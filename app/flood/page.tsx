import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /floods.
export default function FloodRedirect() {
  redirect("/floods");
}
