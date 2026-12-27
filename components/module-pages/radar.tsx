import AnalysisWorkspace from "@/components/analysis-workspace";
import { ReadyOnly } from '@/components/ready-places';
import FusionPanel from "@/components/fusion-panel";
export default function RadarPage() {
  return <><AnalysisWorkspace mode="sar" /><ReadyOnly has="both"><FusionPanel /></ReadyOnly></>;
}
