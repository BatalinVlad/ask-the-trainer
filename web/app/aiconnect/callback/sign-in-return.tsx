"use client";

import { useEffect } from "react";
import { finishSignIn } from "@tensorpass/aiconnect/callback";

export function SignInReturn() {
  useEffect(() => {
    finishSignIn();
  }, []);
  return (
    <p className="p-6 text-sm text-[#5d7286]">Finishing sign in. You can close this window.</p>
  );
}
