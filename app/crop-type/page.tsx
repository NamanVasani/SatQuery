import AccuracyNote from "@/components/accuracy-note";
import CropTypeTabs from "@/components/crop-type-tabs";
export default function CropTypePage() {
  return <><CropTypeTabs /><AccuracyNote models={["crop-type"]} /></>;
}
