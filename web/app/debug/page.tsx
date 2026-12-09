import type { Metadata } from "next";
import { DebugConsole } from "../debug-console";

export const metadata: Metadata = {
  title: "Debug — Ask the Trainer",
  description: "Retrieval trace, scores, citations, and indexed chunks.",
};

export default function DebugPage() {
  return <DebugConsole />;
}
