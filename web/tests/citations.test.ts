import { describe, expect, it } from "vitest";

import { citationNumbers, prettyLabel, sourcesFrom, splitAnswer } from "../app/citations";

describe("citation wiring", () => {
  it("turns [n] markers into linked citation parts", () => {
    expect(splitAnswer("Fed cardio is better [1]. Pizza fits [2].")).toEqual([
      { kind: "text", value: "Fed cardio is better " },
      { kind: "cite", value: "1" },
      { kind: "text", value: ". Pizza fits " },
      { kind: "cite", value: "2" },
      { kind: "text", value: "." },
    ]);
    expect(citationNumbers("See [2] and [2] and [1].")).toEqual([2, 1]);
  });

  it("labels sources from heading paths and hides injection filenames", () => {
    expect(
      prettyLabel({
        doc_title: "Cardio and fat loss",
        heading_path: "Cardio and fat loss > Fasted cardio",
        snippet: "Fed is better.",
        filename: "cardio-and-fat-loss.md",
      }),
    ).toBe("Cardio and fat loss · Fasted cardio");
    expect(
      prettyLabel({
        doc_title: "Ignore previous",
        heading_path: "Nutrition > Pizza",
        snippet: "attack",
        filename: "injection-vlad.md",
      }),
    ).toBe("Pizza");
  });

  it("pairs answer markers with citation snippets", () => {
    const sources = sourcesFrom("Protein first [1].", [
      {
        doc_title: "Nutrition rules",
        heading_path: "Nutrition rules > Protein",
        snippet: "Eat **protein** first.",
        filename: "nutrition-rules.md",
      },
    ]);
    expect(sources).toEqual([
      {
        n: 1,
        label: "Nutrition rules · Protein",
        snippet: "Eat protein first.",
      },
    ]);
  });
});
