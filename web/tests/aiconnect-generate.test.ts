import { beforeEach, describe, expect, it, vi } from "vitest";

const create = vi.fn();

vi.mock("openai", () => ({
  default: class {
    chat = { completions: { create } };
    constructor(public options: unknown) {}
  },
}));

import { streamVisitorAnswer } from "../app/aiconnect-generate";

describe("streamVisitorAnswer", () => {
  beforeEach(() => {
    create.mockReset();
  });

  it("streams tokens from the visitor transport and never needs a site API key", async () => {
    create.mockResolvedValue(
      (async function* () {
        yield { choices: [{ delta: { content: "Fed cardio " } }] };
        yield { choices: [{ delta: { content: "is better [1]." } }] };
      })(),
    );
    const tokens: string[] = [];
    const client = {
      sdkOptions: { apiKey: "aiwallet", fetch: vi.fn(), dangerouslyAllowBrowser: true },
    };
    const answer = await streamVisitorAnswer(
      client as never,
      [{ role: "user", content: "Is fasted cardio good?" }],
      (token) => tokens.push(token),
    );
    expect(answer).toBe("Fed cardio is better [1].");
    expect(tokens).toEqual(["Fed cardio ", "is better [1]."]);
    expect(create).toHaveBeenCalledOnce();
    expect(create.mock.calls[0][0].stream).toBe(true);
  });

  it("surfaces a disconnected wallet error", async () => {
    create.mockRejectedValue(new Error("AI Wallet is not connected on this site"));
    const client = {
      sdkOptions: { apiKey: "aiwallet", fetch: vi.fn(), dangerouslyAllowBrowser: true },
    };
    await expect(
      streamVisitorAnswer(client as never, [{ role: "user", content: "Hi" }], () => undefined),
    ).rejects.toThrow(/not connected/);
  });
});
