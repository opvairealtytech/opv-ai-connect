export default function Loading() {
  return (
    <main
      aria-busy="true"
      className="mx-auto flex min-h-screen w-full max-w-5xl items-center px-6 py-16 sm:px-10"
    >
      <p role="status" className="text-sm text-slate-700">
        Loading OPV AI Connect…
      </p>
    </main>
  );
}
