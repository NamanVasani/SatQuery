import { redirect } from "next/navigation";
// Ask SatQuery was removed as a module (23 Dec): the Home search box asks instead.
export default function AskRedirect() {
  redirect("/");
}
