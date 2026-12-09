import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

/**
 * Boutons de l'application. Hiérarchie : un seul bouton principal par écran
 * (`default`, bleu plein) ; les autres en `outline` (contour) ou `ghost`/`link`
 * (discrets). Icônes de 20 px ; zone tactile ≥ 44 px sur téléphone.
 */
const buttonVariants = cva(
  "vse-btn inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl text-sm font-semibold transition-all disabled:pointer-events-none disabled:opacity-50 max-sm:min-h-11 [&_svg]:pointer-events-none [&_svg]:mx-0 [&_svg:not([class*='size-'])]:size-5 shrink-0 [&_svg]:shrink-0 outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive",
  {
    variants: {
      variant: {
        default: "vse-btn-primary bg-primary text-primary-foreground",
        destructive:
          "bg-destructive text-white hover:bg-destructive/90 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40 dark:bg-destructive/60",
        outline:
          "vse-btn-outline border bg-transparent shadow-xs dark:bg-transparent dark:border-input",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-secondary/80",
        ghost: "hover:bg-accent dark:hover:bg-accent/50",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4 py-2 has-[>svg]:px-3",
        sm: "h-8 gap-2 px-4 has-[>svg]:px-2",
        lg: "h-10 px-6 has-[>svg]:px-4",
        // Zone tactile d'au moins 44 × 44 px sur téléphone (max-sm).
        icon: "size-9 max-sm:size-11",
        "icon-sm": "size-8 max-sm:size-11",
        "icon-lg": "size-10 max-sm:size-11",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

function Button({
  className,
  variant,
  size,
  asChild = false,
  onPointerDown,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
  }) {
  const Comp = asChild ? Slot : "button";
  const primary = (variant ?? "default") === "default" && !asChild;

  // Onde au clic du bouton principal (400 ms), partie de l'endroit touché.
  const ripple = (event: React.PointerEvent<HTMLButtonElement>) => {
    onPointerDown?.(event);
    if (!primary || event.defaultPrevented) return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const target = event.currentTarget;
    const box = target.getBoundingClientRect();
    const wave = document.createElement("span");
    wave.className = "vse-ripple";
    wave.setAttribute("aria-hidden", "true");
    wave.style.left = `${event.clientX - box.left}px`;
    wave.style.top = `${event.clientY - box.top}px`;
    target.appendChild(wave);
    wave.addEventListener("animationend", () => wave.remove(), { once: true });
  };

  return (
    <Comp
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      onPointerDown={ripple}
      {...props}
    />
  );
}

export { Button, buttonVariants };
