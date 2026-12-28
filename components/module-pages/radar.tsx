import AnalysisWorkspace from "@/components/analysis-workspace";
import { useSatQuery } from '@/components/satquery-provider';
import FusionPanel from "@/components/fusion-panel";
export default function RadarPage() {
  const { readyPlace } = useSatQuery();
  return <><AnalysisWorkspace mode="sar" /><FusionPanel key={readyPlace?.id} /></>;
}
