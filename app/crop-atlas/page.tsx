import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /farms/atlas.
export default function CropAtlasRedirect() {
  redirect("/farms/atlas");
}
