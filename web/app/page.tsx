import type { Metadata } from "next";
import { AskChat } from "./ask-chat";

export const metadata: Metadata = {
  title: "Ask the Trainer",
  description: "Ask Vlad or Nico a training and nutrition question.",
};

export default function Home() {
  return <AskChat />;
}
