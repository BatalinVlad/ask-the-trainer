import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const openPicker = vi.fn();
const disconnect = vi.fn();
let connectState: { status: string; providerName?: string; model?: string; session?: unknown } = {
  status: "disconnected",
};

vi.mock("@tensorpass/aiconnect-react", () => ({
  useAiConnect: () => ({
    client: {
      installUrl: "https://example.test/wallet",
      disconnect,
      sdkOptions: { apiKey: "aiwallet", fetch: vi.fn(), dangerouslyAllowBrowser: true },
    },
    state: connectState,
    openPicker,
  }),
}));

vi.mock("../app/session-client", () => ({
  useAccount: () => ({ email: "client@ask.local", role: "client", slug: null }),
  enqueue: async (task: () => Promise<unknown>) => task(),
  switchSession: async (slug: string) => ({ trainer_id: "coach-1", slug, name: "Vlad" }),
}));

vi.mock("../app/aiconnect-generate", () => ({
  visitorChat: () => async (_messages: unknown, onToken: (token: string) => void) => {
    onToken("Fed cardio is usually better [1].");
    return "Fed cardio is usually better [1].";
  },
}));

import { AskChat } from "../app/ask-chat";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AskChat AI Connect mode", () => {
  beforeEach(() => {
    openPicker.mockReset();
    disconnect.mockReset();
    connectState = { status: "disconnected" };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo) => {
        const url = String(input);
        if (url.endsWith("/api/trainers")) {
          return jsonResponse([{ id: "coach-1", slug: "vlad", name: "Vlad", focus: "Flexible", bio: "Protein first." }]);
        }
        if (url.endsWith("/api/packs")) {
          return jsonResponse([{ slug: "vlad", name: "Vlad" }]);
        }
        return jsonResponse({ detail: "unexpected" }, 500);
      }),
    );
  });

  it("opens the connect window when Your AI is selected and the wallet is disconnected", async () => {
    render(<AskChat />);
    await screen.findByRole("heading", { name: "Ask Coach Vlad" });
    await userEvent.click(screen.getByRole("button", { name: /Can I eat pizza on a cut/ }));
    expect(openPicker).toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Connect your AI");
  });

  it("retrieves on the server, answers with the visitor model, then cites", async () => {
    connectState = {
      status: "connected",
      providerName: "ChatGPT",
      model: "gpt",
      session: {},
    };
    const fetchMock = vi.fn(async (input: RequestInfo, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/trainers")) {
        return jsonResponse([{ id: "coach-1", slug: "vlad", name: "Vlad" }]);
      }
      if (url.endsWith("/api/packs")) {
        return jsonResponse([{ slug: "vlad", name: "Vlad" }]);
      }
      if (url.endsWith("/api/ask/prepare")) {
        return jsonResponse({
          ready: true,
          messages: [{ role: "user", content: "facts" }],
          answer: null,
          citations: [],
          trace: {
            chunks: [
              {
                trainer_id: "coach-1",
                trainer_slug: "vlad",
                filename: "cardio-and-fat-loss.md",
                heading_path: "Cardio and fat loss > Fasted cardio",
                text: "Fed cardio is usually better.",
                score: 0.72,
              },
            ],
            style_examples: [],
            dense_max: 0.72,
            max_score: 0.72,
            threshold: 0.42,
            reason: "prepared",
            generation: "aiconnect",
            chat_called: false,
          },
        });
      }
      if (url.endsWith("/api/ask/cite")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { answer: string };
        expect(body.answer).toContain("[1]");
        return jsonResponse({
          answer: "Fed cardio is usually better [1].",
          citations: [
            {
              doc_title: "Cardio and fat loss",
              heading_path: "Cardio and fat loss > Fasted cardio",
              snippet: "Fed cardio is usually better.",
              filename: "cardio-and-fat-loss.md",
            },
          ],
          trace: {
            reason: "answered",
            generation: "aiconnect",
            chat_called: true,
            dense_max: 0.72,
            threshold: 0.42,
            chunks: [
              {
                trainer_slug: "vlad",
                filename: "cardio-and-fat-loss.md",
                heading_path: "Cardio and fat loss > Fasted cardio",
                text: "Fed cardio is usually better.",
                score: 0.72,
              },
            ],
          },
        });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<AskChat />);
    await screen.findByRole("heading", { name: "Ask Coach Vlad" });
    await userEvent.click(screen.getByRole("button", { name: /Is fasted cardio good/ }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Citation 1" })).toBeInTheDocument();
    });
    expect(screen.getAllByText(/Fed cardio is usually better/).length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("trace-panel")[0]).toHaveTextContent("answered");
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/ask/prepare"))).toBe(true);
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/ask/cite"))).toBe(true);
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/api/ask/stream"))).toBe(false);
  });
});
