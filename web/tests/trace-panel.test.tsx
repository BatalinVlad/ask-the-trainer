import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { TracePanel } from "../app/trace-panel";

describe("TracePanel", () => {
  it("asks for a question before a trace exists", () => {
    render(<TracePanel trace={null} />);
    expect(screen.getByText(/Ask a question to inspect retrieval/)).toBeInTheDocument();
  });

  it("renders gate scores, chunks, and voice-only style hits", () => {
    render(
      <TracePanel
        highlight={1}
        trace={{
          reason: "answered",
          dense_max: 0.72,
          threshold: 0.42,
          generation: "aiconnect",
          chat_called: true,
          chunks: [
            {
              score: 0.72,
              trainer_slug: "vlad",
              filename: "cardio-and-fat-loss.md",
              heading_path: "Cardio and fat loss > Fasted cardio",
              text: "Fasted cardio is not required.",
            },
          ],
          style_examples: [
            { score: 0.81, trainer_slug: "vlad", question: "Can I do fasted squats?" },
          ],
        }}
      />,
    );
    expect(screen.getByTestId("trace-panel")).toHaveTextContent("answered");
    expect(screen.getByTestId("trace-panel")).toHaveTextContent("dense 0.720 / 0.42");
    expect(screen.getByText(/Fasted cardio is not required/)).toBeInTheDocument();
    expect(screen.getByText(/Voice only/)).toBeInTheDocument();
    expect(screen.getByText(/fasted squats/)).toBeInTheDocument();
  });
});
