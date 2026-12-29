"use client";

import { useEffect } from "react";

export default function ErrorPage({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}) {
  useEffect(() => {
    console.error("Unhandled application error", error);
  }, [error]);

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col items-start justify-center px-6 py-16 sm:px-10">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-950">
        Something went wrong
      </h1>
      <p
        role="alert"
        className="mt-3 max-w-prose text-base leading-7 text-slate-700"
      >
        The page could not be displayed. Try again, or contact your
        administrator if the problem continues.
      </p>
      <button
        className="mt-6 min-h-11 rounded-md bg-slate-950 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 focus-visible:outline-offset-4"
        onClick={() => retry()}
        type="button"
      >
        Try again
      </button>
    </main>
  );
}
