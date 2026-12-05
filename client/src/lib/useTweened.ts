import { useEffect, useRef, useState } from "react";

/** Vrai si l'utilisateur a demandé moins d'animations (réglage du système). */
function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Fait glisser une série de valeurs de son ancien état vers le nouveau (courbe « ease-out »).
 *
 * Les graphiques du tableau de bord se redessinent à chaque mesure reçue du compteur : sans
 * transition, une barre ou une part qui change « saute » et l'œil ne voit pas ce qui a bougé.
 * Seule la géométrie est animée ; les valeurs affichées en texte restent les valeurs exactes.
 *
 * Rendu immédiat (sans animation) au premier affichage, quand le nombre de points change, si
 * l'utilisateur préfère moins d'animations ou si le navigateur n'a pas requestAnimationFrame.
 */
export function useTweened(target: number[], duration = 600): number[] {
  const [shown, setShown] = useState<number[]>(target);
  const shownRef = useRef<number[]>(target);
  const key = target.join("|");

  useEffect(() => {
    const start = shownRef.current;
    const instant =
      start.length !== target.length ||
      typeof window === "undefined" ||
      typeof window.requestAnimationFrame !== "function" ||
      prefersReducedMotion();
    if (instant) {
      shownRef.current = target;
      setShown(target);
      return;
    }
    const began = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const progress = Math.min(1, (now - began) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      const next = target.map((value, index) => start[index] + (value - start[index]) * eased);
      shownRef.current = next;
      setShown(next);
      if (progress < 1) frame = window.requestAnimationFrame(step);
    };
    frame = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(frame);
    // `key` résume `target` : un nouveau tableau aux mêmes valeurs ne relance rien.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, duration]);

  // Nombre de points différent (changement de période) : la cible, sans attendre l'effet.
  return shown.length === target.length ? shown : target;
}
