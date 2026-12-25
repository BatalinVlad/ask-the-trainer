"use client";

import type { ConnectionState } from "@tensorpass/aiconnect";

type ConnectBarProps = {
  state: ConnectionState;
  installUrl?: string;
  onConnect: () => void;
  onDisconnect: () => void;
};

export function connectionLabel(state: ConnectionState): string {
  if (state.status === "checking") return "Checking AI Wallet…";
  if (state.status === "connecting") return "Waiting for approval…";
  if (state.status === "signingIn") return `Signing in with ${state.account}…`;
  if (state.status === "connected") {
    return `Connected · ${state.providerName}${state.model ? ` · ${state.model}` : ""}`;
  }
  if (state.status === "noWallet") return "AI Wallet is not installed";
  if (state.status === "error") return state.message;
  return "Your AI is not connected";
}

export function ConnectBar({ state, installUrl, onConnect, onDisconnect }: ConnectBarProps) {
  const connected = state.status === "connected";
  const busy = state.status === "checking" || state.status === "connecting" || state.status === "signingIn";

  return (
    <div
      className="flex flex-wrap items-center gap-2 rounded-2xl border border-[#d7e6f4] bg-white/80 px-3 py-2"
      data-testid="connect-bar"
      data-status={state.status}
    >
      <span
        className={`h-2 w-2 rounded-full ${
          connected ? "bg-[#1d6b45]" : state.status === "error" ? "bg-[#c56a1a]" : "bg-[#8aa0b3]"
        }`}
        aria-hidden
      />
      <p className="min-w-0 flex-1 text-xs text-[#5d7286]" data-testid="connect-status">
        {connectionLabel(state)}
      </p>
      {connected ? (
        <button
          type="button"
          onClick={onDisconnect}
          className="rounded-full border border-[#d7e6f4] px-3 py-1 text-xs font-medium text-[#2b7eb8] hover:border-[#8ec4ef]"
        >
          Disconnect
        </button>
      ) : (
        <button
          type="button"
          onClick={onConnect}
          disabled={busy}
          className="rounded-full bg-[#16324a] px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
        >
          Connect your AI
        </button>
      )}
      {state.status === "noWallet" ? (
        <p className="w-full text-xs leading-5 text-[#9a5b16]" data-testid="wallet-missing">
          Install{" "}
          <a
            href={installUrl || "https://tensorpass.app"}
            className="font-medium text-[#2b7eb8] underline"
            target="_blank"
            rel="noreferrer"
          >
            AI Wallet
          </a>{" "}
          or sign in with OpenRouter from the connect window.
        </p>
      ) : null}
      {state.status === "error" ? (
        <p className="w-full text-xs text-[#c56a1a]" role="alert">
          {state.message}
        </p>
      ) : null}
    </div>
  );
}
