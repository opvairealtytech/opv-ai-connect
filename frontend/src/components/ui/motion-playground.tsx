"use client";

import { ArrowRight, Pause, Play, RotateCcw } from "lucide-react";
import { MotionConfig, motion } from "motion/react";
import { useState, useSyncExternalStore } from "react";
import {
  fadeIn,
  fadeUp,
  floating,
  motionTiming,
  scaleIn,
  staggered,
} from "@/lib/animations/motion";
import { useGsapScrollReveal } from "@/lib/animations/use-gsap-scroll-reveal";

const entranceSamples = [
  { name: "Fade in", variants: fadeIn },
  { name: "Fade up", variants: fadeUp },
  { name: "Scale in", variants: scaleIn },
];

const reducedMotionQuery = "(prefers-reduced-motion: reduce)";

function subscribeToReducedMotion(onChange: () => void) {
  const mediaQuery = window.matchMedia(reducedMotionQuery);
  mediaQuery.addEventListener("change", onChange);

  return () => mediaQuery.removeEventListener("change", onChange);
}

function getReducedMotionPreference() {
  return window.matchMedia(reducedMotionQuery).matches;
}

export function MotionPlayground() {
  const [replay, setReplay] = useState(0);
  const [isFloating, setIsFloating] = useState(false);
  const prefersReducedMotion = useSyncExternalStore(
    subscribeToReducedMotion,
    getReducedMotionPreference,
    () => false,
  );
  const scrollRevealRef = useGsapScrollReveal<HTMLDivElement>();
  const floatingActive = isFloating && !prefersReducedMotion;

  return (
    <MotionConfig reducedMotion="user">
      <div className="ds-motion-playground">
        <div className="ds-motion-controls">
          <motion.button
            className="ds-motion-action"
            onClick={() => setReplay((count) => count + 1)}
            type="button"
            transition={{ duration: motionTiming.fast }}
            whileHover={prefersReducedMotion ? undefined : { y: -1 }}
            whileTap={prefersReducedMotion ? undefined : { scale: 0.98 }}
          >
            <RotateCcw aria-hidden="true" size={16} />
            Replay entrance samples
          </motion.button>
          <motion.button
            aria-pressed={floatingActive}
            className="ds-motion-action ds-motion-action--quiet"
            disabled={prefersReducedMotion}
            onClick={() => setIsFloating((active) => !active)}
            type="button"
            transition={{ duration: motionTiming.fast }}
            whileHover={prefersReducedMotion ? undefined : { y: -1 }}
            whileTap={prefersReducedMotion ? undefined : { scale: 0.98 }}
          >
            {floatingActive ? (
              <Pause aria-hidden="true" size={16} />
            ) : (
              <Play aria-hidden="true" size={16} />
            )}
            {floatingActive ? "Pause floating motion" : "Play floating motion"}
          </motion.button>
          {prefersReducedMotion ? (
            <span className="ds-motion-note" role="status">
              Reduced motion is on; movement is minimized.
            </span>
          ) : null}
        </div>

        <div className="ds-motion-samples">
          {entranceSamples.map(({ name, variants }, index) => (
            <motion.div
              animate="visible"
              className="ds-motion-sample"
              initial={replay === 0 ? false : "hidden"}
              key={`${name}-${replay}`}
              variants={variants}
            >
              <span className="ds-motion-sample__index">0{index + 1}</span>
              <span>{name}</span>
            </motion.div>
          ))}
          <motion.div
            animate={floatingActive ? "float" : "rest"}
            className="ds-motion-sample ds-motion-sample--float"
            variants={floating}
          >
            <span className="ds-motion-sample__mark">
              <ArrowRight aria-hidden="true" size={18} />
            </span>
            <span>Floating</span>
          </motion.div>
        </div>

        <motion.ul
          animate="visible"
          className="ds-stagger-list"
          initial={replay === 0 ? false : "hidden"}
          key={`stagger-${replay}`}
          variants={staggered}
        >
          {["One", "Two", "Three"].map((item) => (
            <motion.li key={item} variants={fadeUp}>
              <span className="ds-stagger-list__dot" />
              Stagger step {item}
            </motion.li>
          ))}
        </motion.ul>

        <div className="ds-scroll-demo" ref={scrollRevealRef}>
          <div className="ds-scroll-demo__copy">
            <p className="ds-kicker">GSAP · ScrollTrigger</p>
            <p>Scroll reveal, with native scrolling intact.</p>
          </div>
          <div
            aria-hidden="true"
            className="ds-scroll-demo__signal"
            data-gsap-reveal=""
          >
            <span />
            <span />
            <span />
          </div>
        </div>

        <p className="ds-motion-footnote">
          Motion timing: {motionTiming.emphasis.toFixed(2)}s emphasis ·{" "}
          {motionTiming.standard.toFixed(2)}s standard. Reduced motion disables
          floating movement and ScrollTrigger reveals.
        </p>
      </div>
    </MotionConfig>
  );
}
