import NightLightsView from "@/components/night-lights-view";
import AccuracyNote from "@/components/accuracy-note";
export default function NightLightsPage() {
  return <><NightLightsView /><AccuracyNote models={["night-lights"]} /></>;
}
