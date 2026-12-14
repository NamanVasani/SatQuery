import AccuracyNote from "@/components/accuracy-note";
import FloodRisk from "@/components/flood-risk";
export default function FloodRiskPage() {
  return <><FloodRisk /><AccuracyNote models={["flood-risk"]} /></>;
}
