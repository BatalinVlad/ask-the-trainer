import OpenAI from "openai";
import type { AiConnect } from "@tensorpass/aiconnect";

export type ChatMessage = { role: "system" | "user" | "assistant"; content: string };

export type StreamChat = (
  messages: ChatMessage[],
  onToken: (token: string) => void,
) => Promise<string>;

/** Stream a grounded answer through the visitor's AI Connect account. */
export async function streamVisitorAnswer(
  client: AiConnect,
  messages: ChatMessage[],
  onToken: (token: string) => void,
): Promise<string> {
  const openai = new OpenAI(client.sdkOptions);
  const stream = await openai.chat.completions.create({
    model: "gpt-4o-mini",
    messages,
    temperature: 0.2,
    stream: true,
  });
  const parts: string[] = [];
  for await (const chunk of stream) {
    const delta = chunk.choices[0]?.delta?.content;
    if (!delta) continue;
    parts.push(delta);
    onToken(delta);
  }
  return parts.join("").trim();
}

export function visitorChat(client: AiConnect): StreamChat {
  return (messages, onToken) => streamVisitorAnswer(client, messages, onToken);
}
