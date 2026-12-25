import type { Metadata } from "next";

import { SignInReturn } from "./sign-in-return";

export const metadata: Metadata = {
  title: "Signing in",
  robots: { index: false, follow: false },
};

export default function SignInCallbackPage() {
  return <SignInReturn />;
}
