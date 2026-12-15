// Headline accuracy of SatQuery's own trained models, in plain words.
// Source of every number: backend/eval/accuracy/results.json (re-run: see docs/MODEL_ACCURACY.md).

export type AccuracyNote = { title: string; headline: string; detail: string; verdict: "Good" | "Okay" | "Weak" };

export const MODEL_ACCURACY: Record<"ask" | "city-report" | "night-lights" | "landcover" | "flood-risk" | "crop-type" | "picture-questions", AccuracyNote[]> = {
  ask: [
    {
      title: "Understanding your question",
      headline: "Picks the right check for 53 of 55 new questions (96%) and the right place for 51 (93%)",
      detail:
        "Tested on 55 questions written before the check and never used for tuning: plain English, spelling mistakes and Hinglish, about places on 6 continents, including impossible ones (the future, counting cars, safe drinking water) that must be refused honestly. The old question helper got only 11 of 38 practice questions right (29%). Mistakes left: when a question names two places (for example a river and a city), it may pick the first one. Always check the place and dates in the “You asked” box.",
      verdict: "Good",
    },
  ],
  "city-report": [
    {
      title: "City report card",
      headline: "PLACEHOLDER",
      detail: "PLACEHOLDER",
      verdict: "Okay",
    },
  ],
  "night-lights": [
    {
      title: "Night-light trends",
      headline: "Showed the right direction for 11 of 11 real events checked (wars, blackouts, growth, steady countries)",
      detail:
        "Checked against what the world knows: lights fell in Ukraine after 2022 (−75%), Sudan after 2023 (−36%), Gaza (−65%), Syria (−61%) and Venezuela (−35%); Hurricane Maria's blackout in Puerto Rico shows as −61% in October 2017; Bangladesh (+125%), India (+108%) and Addis Ababa (+103%) grew; the Netherlands and Japan stayed within ±2%. Year-to-year wiggles of about ±10% are normal, blackouts of only a few days can be missed, and the brightest city centres are capped in free mode. Good for trends, not exact values.",
      verdict: "Good",
    },
  ],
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
      title: "Flood risk (worldwide model)",
      headline: "Ranks flood-prone land well in 6 of 7 test regions it never saw (score 0.78–0.91)",
      detail:
        "Trained on 10 river regions on 6 continents, then tested on 7 other regions (Pakistan, Sudan, Bolivia, USA, Germany and two in India) against a separate 37-year Landsat water record. In India it is about as good as the old India-only model that had learnt those very places. 'Very high' land really was seen wet 92% of the time in Kerala and 85% in Sudan, but only about half in Pakistan and Odisha. Weak in the Bolivian Amazon plains (no better than guessing), where floods sit under grass and forest. Coastal surges and flash floods are not covered.",
      verdict: "Okay",
    },
  ],
  "crop-type": [
    {
      title: "Crop map (worldwide model)",
      headline: "Right for about 6 in 10 fields in a new area of a known country, about 2 in 10 in a country never seen",
      detail:
        "Trained and tested on 6,013 surveyed fields in 8 countries (USA, France, Germany, India, Mali, Tanzania, Kenya, Brazil). Tested on whole areas left out of training: Germany 74%, USA 38%, France 31%, Mali 54%, India only 8% (the winter crops of Uttar Pradesh / Bihar are mostly confused). Leaving out a whole country drops it to 0-49%. Use the map as a rough first guess, never as a survey.",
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
