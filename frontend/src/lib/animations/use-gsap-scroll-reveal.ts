"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useEffect, useRef } from "react";

export function useGsapScrollReveal<T extends HTMLElement>() {
  const scopeRef = useRef<T>(null);

  useEffect(() => {
    const scope = scopeRef.current;

    if (!scope) {
      return;
    }

    gsap.registerPlugin(ScrollTrigger);
    const context = gsap.context(() => {
      const media = gsap.matchMedia();

      media.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          "[data-gsap-reveal]",
          { autoAlpha: 0, y: 12 },
          {
            autoAlpha: 1,
            duration: 0.5,
            ease: "power3.out",
            scrollTrigger: {
              once: true,
              start: "top 86%",
              trigger: "[data-gsap-reveal]",
            },
            y: 0,
          },
        );
      });

      return () => media.revert();
    }, scope);

    return () => context.revert();
  }, []);

  return scopeRef;
}
