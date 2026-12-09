import type { Metadata } from "next";

import { LoginScreen } from "../login-screen";

export const metadata: Metadata = {
  title: "Sign in — Ask the Trainer",
  description: "Sign in as a client or as one of the coaches.",
};

export default function LoginPage() {
  return <LoginScreen />;
}
