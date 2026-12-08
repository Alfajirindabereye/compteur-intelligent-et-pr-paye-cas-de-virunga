import { describe, expect, it, vi } from "vitest";
import { installNgrokWarningBypass, isNgrokHost } from "./ngrokWarning";

function fakeWindow(href: string) {
  const location = new URL(href);
  const fetch = vi.fn(async () => new Response("{}"));
  return { location, fetch } as unknown as Window & { fetch: typeof fetch };
}

function sentHeaders(win: { fetch: unknown }, original: ReturnType<typeof vi.fn>) {
  const init = original.mock.calls[0][1] as RequestInit | undefined;
  return new Headers(init?.headers);
}

describe("contournement de l'avertissement ngrok", () => {
  it("reconnaît les domaines ngrok seulement", () => {
    expect(isNgrokHost("platter-purveyor-fiddling.ngrok-free.dev")).toBe(true);
    expect(isNgrokHost("localhost")).toBe(false);
    expect(isNgrokHost("ngrok-free.dev.exemple.cd")).toBe(false);
  });

  it("ajoute l'en-tête aux appels /api/ sur un domaine ngrok, en gardant les autres", async () => {
    const win = fakeWindow("https://demo.ngrok-free.dev/");
    const original = win.fetch;
    expect(installNgrokWarningBypass(win)).toBe(true);
    await win.fetch("/api/dashboard/", { headers: { Authorization: "Bearer x" } });
    const headers = sentHeaders(win, original);
    expect(headers.get("ngrok-skip-browser-warning")).toBe("1");
    expect(headers.get("Authorization")).toBe("Bearer x");
  });

  it("ne touche ni les autres chemins, ni les autres origines", async () => {
    const win = fakeWindow("https://demo.ngrok-free.dev/");
    const original = win.fetch;
    installNgrokWarningBypass(win);
    await win.fetch("https://api.exemple.com/api/x");
    await win.fetch("/assets/logo.png");
    expect(original.mock.calls.every(call => call[1] === undefined)).toBe(true);
  });

  it("ne s'installe pas en local ni en production", () => {
    const win = fakeWindow("http://localhost:8000/");
    const original = win.fetch;
    expect(installNgrokWarningBypass(win)).toBe(false);
    expect(win.fetch).toBe(original);
  });
});
