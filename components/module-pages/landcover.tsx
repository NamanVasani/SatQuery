import AccuracyNote from "@/components/accuracy-note";
import AnalysisWorkspace from "@/components/analysis-workspace";
import { ReadyOnly } from '@/components/ready-places';
import SceneQuestion from "@/components/scene-question";
export default function LandcoverPage() {
  return <><AnalysisWorkspace mode="landcover" /><ReadyOnly has="scene_questions"><SceneQuestion /></ReadyOnly><AccuracyNote models={["landcover", "picture-questions"]} /></>;
}
