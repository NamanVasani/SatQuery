import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /floods/monsoon.
export default function MonsoonRedirect() {
  redirect("/floods/monsoon");
}
