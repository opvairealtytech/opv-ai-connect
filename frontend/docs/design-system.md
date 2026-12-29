# OPV AI Connect design system

The system provides reusable UI primitives alongside the OPV AI Connect landing page concept. Shared primitives retain their purple palette; the landing page uses its own green, cream and gold palette to match the supplied reference. Its product mockups and workflow illustrations are original interface concepts, not live service screens.

## Tokens

`src/styles/tokens.css` is the source of truth. Semantic custom properties live in `:root`; Tailwind CSS v4 `@theme inline` aliases them into utilities such as `bg-brand-primary`, `text-text-secondary`, `font-display`, `shadow-elevation-soft`, and `rounded-ui-control`.

| Role                    | Token                                                                                                                                   |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Brand                   | `--brand-primary`, `--brand-primary-dark`, `--brand-deep`, `--brand-dark-section`, `--brand-lavender`, `--brand-light-blue`             |
| Surface                 | `--background-page`, `--background-muted`, `--background-dark`                                                                          |
| Text                    | `--text-primary`, `--text-secondary`, `--text-inverse`                                                                                  |
| Borders and interaction | `--border-default`, `--border-strong`, `--interactive-hover`, `--interactive-active`, `--interactive-focus`                             |
| Status                  | `--state-success`, `--state-success-surface`, `--state-warning`, `--state-warning-surface`, `--state-error`, `--state-error-surface`    |
| Gradients               | `--gradient-brand`, `--gradient-deep`, `--gradient-wash`                                                                                |
| Depth and shape         | `--shadow-soft`, `--shadow-raised`, `--shadow-focus`, `--radius-control`, `--radius-card`, `--radius-panel`, `--radius-pill`            |
| Rhythm and layout       | `--space-*`, `--layout-gutter`, `--layout-container-content`, `--layout-container-wide`, `--section-space-y`, `--section-space-compact` |
| Layers and motion       | `--z-base`, `--z-sticky`, `--z-overlay`, `--z-toast`, `--duration-*`, `--ease-*`                                                        |

Use the dark brand colors for text on light backgrounds and the white inverse text on dark surfaces. The primary purple is used with white text for primary controls; secondary, warning, success, and error states use their named surfaces and text colors rather than color alone.

## Typography

Manrope is the display/heading face and Inter is the body face. They are loaded with `next/font/google`, self-hosted by Next.js, and rendered with `font-display: swap` plus system fallbacks to reduce layout shift and avoid browser font requests to Google. Both font families are distributed under the SIL Open Font License.

The fluid scale is exposed as `--type-display`, `--type-h1` through `--type-h6`, `--type-body-large`, `--type-body-standard`, `--type-small`, and `--type-caption`. Use `text-display`/`text-h1` through `text-h6` or the corresponding `type-*` classes. Keep paragraph and caption text readable at narrow widths; do not use captions for essential instructions.

## Components

Components in `src/components/ui` are typed, semantic, and server-renderable unless interaction requires a client component.

```tsx
import { ArrowRight } from "lucide-react";
import { Button, LinkButton } from "@/components/ui/button";
import { Container, Section, SectionHeading } from "@/components/ui/layout";

export function ExampleSection() {
  return (
    <Section aria-labelledby="example-title">
      <Container>
        <SectionHeading
          description="A short explanation."
          id="example-title"
          title="A useful heading"
        />
        <Button leadingIcon={<ArrowRight size={16} />}>Continue</Button>
        <LinkButton href="/settings" variant="outline">
          Open settings
        </LinkButton>
      </Container>
    </Section>
  );
}
```

- `Button`, `LinkButton`, and `IconButton` support primary, secondary, outline, ghost, and dark treatments; small, standard, and large sizing; visible focus; disabled states; and leading/trailing icons. Loading buttons expose `aria-busy` and disable repeat activation. Give `IconButton` an `aria-label`.
- `Container` uses a namespaced class to avoid colliding with Tailwind's built-in `container` utility. Its default content width caps at 1280px; `wide` and `narrow` are explicit width variants. `Section` provides default, compact, and zero vertical rhythm.
- `SectionHeading` supports an eyebrow, description, alignment, and an explicit heading level. Connect sections to their heading with `aria-labelledby`.
- `Badge` offers neutral, brand, success, warning, and error variants. Include a text label for state.
- `cn` combines conditional classes with Tailwind Merge when a consumer needs to override utilities.

Buttons use native button semantics; links remain links. Do not simulate navigation with a button or use a disabled anchor without preventing activation and removing it from the tab order.

## Responsive rules

Layouts are mobile-first. The centered content width caps at 1280px by default. Horizontal gutters are 20px below 768px, 32px from 768px to 1023px, and fluid from 48px to 64px on desktop; vertical section rhythm uses `clamp()`. Verify content at 360px, 390px, 768px, 1024px, 1280px, 1440px, and 1920px; let text and controls wrap instead of introducing horizontal scrolling.

## Accessibility requirements

- Meet WCAG 2.2 AA contrast targets for text, controls, focus indicators, and status communication.
- Keep all controls keyboard-operable with a visible `:focus-visible` indicator and at least a 44px touch target where practical.
- Use semantic headings in document order, accessible names for icon-only controls, and status text alongside status color.
- Keep readable content in server-rendered markup; do not rely on animation or JavaScript for essential information.
- Respect `prefers-reduced-motion` in CSS and animation utilities.

## Development preview

Run `npm run dev` and open [http://localhost:3000/design-system](http://localhost:3000/design-system). The route returns a 404 in production builds and is excluded from search indexing. The root homepage is the OPV AI Connect landing page concept.

Future landing sections should compose these tokens, `Container`, `Section`, `SectionHeading`, buttons, and badges. Keep section-specific composition local, use new tokens only for a demonstrated semantic need, and avoid turning each section into a repeated card grid.
