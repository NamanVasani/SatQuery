import AccuracyNote from "@/components/accuracy-note";
import AnalysisWorkspace from "@/components/analysis-workspace";
import { useSatQuery } from '@/components/satquery-provider';
import SceneQuestion from "@/components/scene-question";
export default function LandcoverPage() {
  const { readyPlace } = useSatQuery();
  return <><AnalysisWorkspace mode="landcover" /><SceneQuestion key={readyPlace?.id} /><AccuracyNote models={["landcover", "picture-questions"]} /></>;
}
