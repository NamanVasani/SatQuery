import { redirect } from "next/navigation";
// Old address (before the 6 modules): it now lives at /farms/crop.
export default function CropTypeRedirect() {
  redirect("/farms/crop");
}
