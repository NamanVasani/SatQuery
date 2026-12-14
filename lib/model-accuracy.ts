// Headline accuracy of SatQuery's own trained models, in plain words.
// Source of every number: backend/eval/accuracy/results.json (re-run: see docs/MODEL_ACCURACY.md).

export type AccuracyNote = { title: string; headline: string; detail: string; verdict: "Good" | "Okay" | "Weak" };

export const MODEL_ACCURACY: Record<"landcover" | "flood-risk" | "crop-type" | "picture-questions", AccuracyNote[]> = {
  landcover: [
    {
      title: "Land cover map",
      headline: "About 3 in 4 pixels (74%) match the official ESA WorldCover map",
      detail:
        "Checked on 9 new places in 8 countries the model never saw (India, Vietnam, Ghana, Canada, Turkey, Australia, Poland, Chile). Water is very reliable (94%), built-up is good (82%), trees and shrubs are fair (66%). Crops, grass and bare ground are often mixed up (46%), so treat that class as rough.",
      verdict: "Okay",
    },
  ],
  "flood-risk": [
    {
      title: "Flood risk",
      headline: "Agrees well with a separate 37-year satellite water record",
      detail:
        "We compared the risk map with where Landsat saw seasonal water from 1984 to 2020 (a source the model never learnt from). 79% of those wet places are marked high risk. But only about half of the high-risk area (46%) was seen wet in that record, so high risk means 'can flood', not 'floods every year'. Only checked in the seven Indian regions the app covers.",
      verdict: "Good",
    },
  ],
  "crop-type": [
    {
      title: "Crop type",
      headline: "Right for about 6 in 10 fields (57%) it had never seen",
      detail:
        "Tested on 1,015 surveyed fields in Uttar Pradesh and Bihar (winter season). Wheat is the most reliable (71%), mustard is fair, sugarcane, other crops and empty fields are often wrong. Rice and maize could not be tested. No other free field survey for India exists, so it is not checked in other states.",
      verdict: "Weak",
    },
  ],
  "picture-questions": [
    {
      title: "Questions about a picture",
      headline: "Correct for 75% of questions on a public test set",
      detail:
        "75% on 10,004 test questions about satellite pictures (RSVQA), 69% on questions about changes between two pictures, and 54% on a harder mixed test (VRSBench). Counting objects and saying where things are is the weakest part.",
      verdict: "Okay",
    },
  ],
};
