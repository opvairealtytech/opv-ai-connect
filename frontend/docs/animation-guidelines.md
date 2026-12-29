# OPV AI Connect animation guidelines

Animation is a small layer of feedback and hierarchy, not a prerequisite for reading or operating the interface. Native scrolling remains in control; do not install a smooth-scroll engine or animate the same property on one element with both Motion and GSAP.

## Shared timing and Motion

`src/lib/animations/motion.ts` is the source for the `fast`, `standard`, and `emphasis` durations and the standard/emphasis easings. It exports reusable `fadeIn`, `fadeUp`, `scaleIn`, `staggered`, and `floating` variants.

Use `motion/react` for localized component interactions, short entrance sequences, and explicitly user-triggered demonstrations. Use one `MotionConfig reducedMotion="user"` boundary where a related group needs a consistent policy. Floating or repeating movement must have an accessible pause control and must not run when reduced motion is requested.

For static, important content, render a complete visible server-side baseline. Do not make essential content depend on a client animation or hide it before hydration. Avoid scroll-triggering every section; reserve reveals for purposeful moments and keep them subtle.

## GSAP and ScrollTrigger

Use GSAP for complex timelines or scroll-linked choreography that cannot be expressed cleanly with CSS or Motion. The client-only `useGsapScrollReveal` example demonstrates scoped setup:

- Register ScrollTrigger only when the client hook runs.
- Scope selectors to the component root.
- Respect the live `prefers-reduced-motion` media query.
- Use one-time triggers rather than creating triggers during scroll callbacks.
- Revert the GSAP context and its media query on unmount to remove tweens, listeners, and ScrollTriggers.
- Keep native page scrolling; do not use ScrollSmoother or hijack wheel/touch input.

Keep GSAP consumers in the routes or components that need them. Do not initialize GSAP globally in the root layout.

## Animation and accessibility checks

- Prefer opacity and transform over layout-affecting properties.
- Ensure animated content remains in the accessibility tree and can be reached by keyboard.
- Provide reduced-motion alternatives; remove spatial/repeating movement and retain a static final state.
- Give any prolonged or looping preview animation a visible pause/resume control.
- Test animation replay, route unmount cleanup, no-JavaScript content, keyboard operation, and reduced motion in a real browser.
- Do not animate an element with both GSAP and Motion, including through nested effects that transform the same element.

Future landing sections should use motion to explain a connection, sequence, or state change. Avoid decorative scroll reveals, parallax on text, delayed access to controls, and motion that changes reading order.
