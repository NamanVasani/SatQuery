import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /land/types.
export default function LandcoverRedirect() {
  redirect("/land/types");
}
