"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

export default function OAuthCallbackPage() {
  const params = useSearchParams();
  const [status, setStatus] = useState<"processing" | "error">("processing");
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    const token = params.get("token");
    const error = params.get("error");

    if (token) {
      localStorage.setItem("at_token", token);
      window.location.replace("/chat");
    } else {
      setStatus("error");
      setErrorMsg(decodeURIComponent(error ?? "Login failed. Please try again."));
    }
  }, [params]);

  if (status === "error") {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-900">
        <div className="text-center space-y-4 px-6 max-w-sm">
          <div className="mx-auto h-12 w-12 rounded-full bg-red-600/20 flex items-center justify-center">
            <svg className="h-6 w-6 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </div>
          <h2 className="text-white font-semibold">Login failed</h2>
          <p className="text-slate-400 text-sm">{errorMsg}</p>
          <a
            href="/"
            className="inline-block mt-2 rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700"
          >
            Try again
          </a>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-screen items-center justify-center bg-slate-900">
      <div className="text-center space-y-3">
        <div className="mx-auto h-10 w-10 animate-spin rounded-full border-4 border-blue-500 border-t-transparent" />
        <p className="text-slate-400 text-sm">Completing sign-in…</p>
      </div>
    </div>
  );
}
