import type { Metadata } from "next";
import { AskChat } from "./ask-chat";

export const metadata: Metadata = {
  title: "Ask Coach Vlad",
  description: "Ask Vlad, Nico, or Rae. See citations and the retrieval trace.",
};

export default function Home() {
  return <AskChat />;
}
