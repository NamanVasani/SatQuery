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
      headline: "Built-up change matched what is known for 12 of 13 cities on 6 continents (Dubai, Lagos, Dhaka grew; Paris, Tokyo stayed flat)",
      detail:
        "Built-up land 2017→2023 from the yearly 10 m land map: Dhaka +11 points, Lagos +9, Dubai +8.5, Nairobi +3, Paris +0.3, Tokyo +0.2, São Paulo +0.1. The miss: tiny Tromsø (+1.6 where flat was expected). The Esri map alone counts tree-lined suburbs as built-up (Houston 94%, Phoenix suburbs 97%), so land built-up in both years is now kept only where ESA WorldCover 2021 also sees roofs or paving: Houston 94% → 50%, Phoenix suburbs (Gilbert) 97% → 70%, London 89% → 65%, Dhaka 79% → 58%, Ahmedabad suburbs 67% → 44%; the change between years is unchanged. Flood risk is the higher of river flooding and heavy-rain flooding (usual wettest day, 1995–2024): Houston now High (river Low, heavy rain High), Phoenix and London stay Very low / Low. Green plants and summer heat follow the weather of those summers (Delhi's very wet May 2023 looked 7 °C cooler). Night lights and river-flood risk are the same numbers as their own pages.",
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
      headline:
        "In a new area of a country it knows, it names one crop for about 1 in 3 fields and is right 8 times in 10; in a country it has never seen it almost always says “not sure” and lists the top 3",
      detail:
        "Tested on 6,013 surveyed fields in 8 countries (USA, France, Germany, India, Mali, Tanzania, Kenya, Brazil), always on areas or whole countries left out of training. New area of a known country: right crop 60%, right crop in the top 3 81%. Country never seen: right crop 35% (was 22% before the local crop mix filter), top 3 66%. When it names a single crop it is right about 80% of the time on average, but only 45% in France. India stays weak (right crop in the top 3 only 22%), so there it says “not sure”. Use the map as a rough first guess, never as a survey.",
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
