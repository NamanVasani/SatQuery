import { redirect } from "next/navigation";
// My places was removed from the app (23 Dec); the backend is kept.
export default function PlacesRedirect() {
  redirect("/");
}
