import AccuracyNote from "@/components/accuracy-note";
import AnalysisWorkspace from "@/components/analysis-workspace";
import SceneQuestion from "@/components/scene-question";
export default function LandcoverPage() {
  return <><AnalysisWorkspace mode="landcover" /><SceneQuestion /><AccuracyNote models={["landcover", "picture-questions"]} /></>;
}
