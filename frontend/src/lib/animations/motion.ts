import type { Variants } from "motion/react";

export const motionTiming = {
  fast: 0.14,
  standard: 0.22,
  emphasis: 0.42,
  ease: [0.2, 0, 0, 1] as const,
  easeEmphasis: [0.22, 1, 0.36, 1] as const,
};

export const fadeIn: Variants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: {
      duration: motionTiming.emphasis,
      ease: motionTiming.easeEmphasis,
    },
  },
};

export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 14 },
  visible: {
    opacity: 1,
    y: 0,
    transition: {
      duration: motionTiming.emphasis,
      ease: motionTiming.easeEmphasis,
    },
  },
};

export const scaleIn: Variants = {
  hidden: { opacity: 0, scale: 0.96 },
  visible: {
    opacity: 1,
    scale: 1,
    transition: {
      duration: motionTiming.emphasis,
      ease: motionTiming.easeEmphasis,
    },
  },
};

export const staggered: Variants = {
  hidden: {},
  visible: {
    transition: { delayChildren: 0.06, staggerChildren: 0.08 },
  },
};

export const floating: Variants = {
  rest: { y: 0 },
  float: {
    y: [0, -6, 0],
    transition: {
      duration: 2.8,
      ease: "easeInOut",
      repeat: Infinity,
    },
  },
};
