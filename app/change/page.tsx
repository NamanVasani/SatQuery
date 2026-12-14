import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /land/change.
export default function ChangeRedirect() {
  redirect("/land/change");
}
