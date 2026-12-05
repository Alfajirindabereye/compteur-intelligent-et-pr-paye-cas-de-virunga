import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useDjangoConsumption } from "./djangoEnergy";
import { useTweened } from "./useTweened";

/** Horloge d'animation pilotée par le test (requestAnimationFrame + performance.now). */
function fakeFrames() {
  let now = 0;
  const callbacks: FrameRequestCallback[] = [];
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => callbacks.push(callback));
  vi.stubGlobal("cancelAnimationFrame", () => undefined);
  return (ms: number) => {
    now += ms;
    const due = callbacks.splice(0);
    due.forEach(callback => callback(now));
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("graphiques en direct", () => {
  it("fait glisser les valeurs d'une mesure à la suivante, puis s'arrête sur la valeur exacte", () => {
    const tick = fakeFrames();
    const { result, rerender } = renderHook(({ values }) => useTweened(values, 600), {
      initialProps: { values: [1, 4] },
    });
    expect(result.current).toEqual([1, 4]); // premier affichage : immédiat

    rerender({ values: [3, 0] }); // nouvelle mesure
    act(() => tick(300));
    const [middle, falling] = result.current;
    expect(middle).toBeGreaterThan(1);
    expect(middle).toBeLessThan(3);
    expect(falling).toBeGreaterThan(0);
    expect(falling).toBeLessThan(4);

    act(() => tick(400));
    expect(result.current).toEqual([3, 0]);
  });

  it("ne fait aucune animation si l'utilisateur préfère moins de mouvement", () => {
    fakeFrames();
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), media: query }));
    const { result, rerender } = renderHook(({ values }) => useTweened(values), { initialProps: { values: [1] } });
    rerender({ values: [5] });
    expect(result.current).toEqual([5]);
  });

  it("suit un changement de période sans passer par des valeurs intermédiaires", () => {
    fakeFrames();
    const { result, rerender } = renderHook(({ values }) => useTweened(values), { initialProps: { values: [1, 2] } });
    rerender({ values: [7, 8, 9] });
    expect(result.current).toEqual([7, 8, 9]);
  });

  it("relit la série de l'historique à chaque mise à jour, sans repasser par « Chargement »", async () => {
    let total = 1.5;
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ period: "24h", label: "", granularity: "hour", from: "", to: "", days: 1,
                                     total_kwh: total, max_kwh: total, points: [{ label: "10h", kwh: total }] }),
                   { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(
      ({ refreshKey }) => useDjangoConsumption("jeton", "24h", "", "", false, refreshKey),
      { initialProps: { refreshKey: 1 } });
    await waitFor(() => expect(result.current.data?.total_kwh).toBe(1.5));

    total = 1.8; // le compteur a envoyé une nouvelle mesure
    const loadingSeen: boolean[] = [];
    rerender({ refreshKey: 2 });
    loadingSeen.push(result.current.isLoading);
    await waitFor(() => expect(result.current.data?.total_kwh).toBe(1.8));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(loadingSeen).toEqual([false]);
  });
});
