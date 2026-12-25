import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ConnectBar, connectionLabel } from "../app/connect-bar";

describe("ConnectBar", () => {
  it("asks a disconnected visitor to connect", async () => {
    const onConnect = vi.fn();
    render(
      <ConnectBar
        state={{ status: "disconnected" }}
        onConnect={onConnect}
        onDisconnect={() => undefined}
      />,
    );
    expect(screen.getByTestId("connect-status")).toHaveTextContent("Your AI is not connected");
    await userEvent.click(screen.getByRole("button", { name: "Connect your AI" }));
    expect(onConnect).toHaveBeenCalledOnce();
  });

  it("explains a missing AI Wallet and keeps a connect path", () => {
    render(
      <ConnectBar
        state={{ status: "noWallet" }}
        installUrl="https://example.test/wallet"
        onConnect={() => undefined}
        onDisconnect={() => undefined}
      />,
    );
    expect(screen.getByTestId("wallet-missing")).toHaveTextContent("AI Wallet");
    expect(screen.getByTestId("wallet-missing")).toHaveTextContent("OpenRouter");
    expect(screen.getByRole("link", { name: "AI Wallet" })).toHaveAttribute(
      "href",
      "https://example.test/wallet",
    );
    expect(screen.getByRole("button", { name: "Connect your AI" })).toBeEnabled();
  });

  it("shows the connected provider and can disconnect", async () => {
    const onDisconnect = vi.fn();
    render(
      <ConnectBar
        state={{
          status: "connected",
          providerName: "Claude",
          model: "claude-sonnet",
          session: {} as never,
        }}
        onConnect={() => undefined}
        onDisconnect={onDisconnect}
      />,
    );
    expect(screen.getByTestId("connect-status")).toHaveTextContent("Connected · Claude · claude-sonnet");
    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(onDisconnect).toHaveBeenCalledOnce();
  });

  it("surfaces wallet errors", () => {
    render(
      <ConnectBar
        state={{ status: "error", message: "The visitor closed the approval window." }}
        onConnect={() => undefined}
        onDisconnect={() => undefined}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("approval window");
    expect(connectionLabel({ status: "checking" })).toMatch(/Checking/);
  });
});
