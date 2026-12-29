"use client";

import "./design-system-preview.css";
import {
  ArrowDown,
  ArrowRight,
  Bell,
  Check,
  ChevronRight,
  CircleHelp,
  Mail,
  MessageCircle,
  Phone,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button, IconButton, LinkButton } from "@/components/ui/button";
import { Container, Section, SectionHeading } from "@/components/ui/layout";
import { MotionPlayground } from "@/components/ui/motion-playground";

const colors = [
  { name: "Primary", token: "--brand-primary", hex: "#702BFF", group: "Brand" },
  {
    name: "Primary dark",
    token: "--brand-primary-dark",
    hex: "#5420D6",
    group: "Brand",
  },
  {
    name: "Deep purple",
    token: "--brand-deep",
    hex: "#270653",
    group: "Brand",
  },
  {
    name: "Dark section",
    token: "--brand-dark-section",
    hex: "#190638",
    group: "Brand",
  },
  {
    name: "Lavender",
    token: "--brand-lavender",
    hex: "#EDE5FF",
    group: "Brand",
  },
  {
    name: "Light blue",
    token: "--brand-light-blue",
    hex: "#DDF5FF",
    group: "Brand",
  },
  {
    name: "Page",
    token: "--background-page",
    hex: "#FFFFFF",
    group: "Surface",
  },
  {
    name: "Muted",
    token: "--background-muted",
    hex: "#F8F6FC",
    group: "Surface",
  },
  {
    name: "Inverse text",
    token: "--text-inverse",
    hex: "#FFFFFF",
    group: "Text",
  },
  {
    name: "Primary text",
    token: "--text-primary",
    hex: "#101828",
    group: "Text",
  },
  {
    name: "Secondary text",
    token: "--text-secondary",
    hex: "#667085",
    group: "Text",
  },
  { name: "Border", token: "--border-default", hex: "#E4E1EB", group: "State" },
  {
    name: "Strong border",
    token: "--border-strong",
    hex: "#7A7288",
    group: "State",
  },
  {
    name: "Hover",
    token: "--interactive-hover",
    hex: "#5420D6",
    group: "State",
  },
  {
    name: "Active",
    token: "--interactive-active",
    hex: "#4214BD",
    group: "State",
  },
  {
    name: "Focus",
    token: "--interactive-focus",
    hex: "#702BFF",
    group: "State",
  },
  { name: "Success", token: "--state-success", hex: "#137A4B", group: "State" },
  {
    name: "Success surface",
    token: "--state-success-surface",
    hex: "#E9F8F0",
    group: "State",
  },
  { name: "Warning", token: "--state-warning", hex: "#8A4B08", group: "State" },
  {
    name: "Warning surface",
    token: "--state-warning-surface",
    hex: "#FFF4DF",
    group: "State",
  },
  { name: "Error", token: "--state-error", hex: "#B42318", group: "State" },
  {
    name: "Error surface",
    token: "--state-error-surface",
    hex: "#FFF0EE",
    group: "State",
  },
];

const typography = [
  {
    name: "Display",
    sample: "Move every message forward.",
    size: "var(--type-display)",
  },
  { name: "Heading 1", sample: "One clear signal.", size: "var(--type-h1)" },
  {
    name: "Heading 2",
    sample: "A calmer way to connect.",
    size: "var(--type-h2)",
  },
  {
    name: "Heading 3",
    sample: "The right channel, in context.",
    size: "var(--type-h3)",
  },
  {
    name: "Heading 4",
    sample: "Built for everyday clarity.",
    size: "var(--type-h4)",
  },
  { name: "Heading 5", sample: "A thoughtful detail.", size: "var(--type-h5)" },
  {
    name: "Heading 6",
    sample: "Small, still considered.",
    size: "var(--type-h6)",
  },
];

const buttonVariants = [
  "primary",
  "secondary",
  "outline",
  "ghost",
  "dark",
] as const;

const channelItems = [
  { icon: MessageCircle, name: "WhatsApp" },
  { icon: Mail, name: "Email" },
  { icon: Phone, name: "Voice" },
  { icon: ShieldCheck, name: "OTP" },
];

export function DesignSystemPreview() {
  return (
    <main className="ds-page">
      <header className="ds-topbar">
        <Container className="ds-topbar__inner">
          <a
            aria-label="OPV AI Connect design system"
            className="ds-wordmark"
            href="#top"
          >
            <span className="ds-wordmark__mark">
              <Sparkles aria-hidden="true" size={16} />
            </span>
            <span>OPV AI Connect</span>
          </a>
          <nav aria-label="Design system sections" className="ds-nav">
            <a href="#tokens">Tokens</a>
            <a href="#components">Components</a>
            <a href="#motion">Motion</a>
          </nav>
          <Badge icon={<span className="ds-status-dot" />} variant="brand">
            Design foundation
          </Badge>
        </Container>
      </header>

      <div id="top">
        <section aria-labelledby="ds-intro-title" className="ds-intro">
          <Container className="ds-intro__layout">
            <div className="ds-intro__copy">
              <p className="ds-kicker">
                <span className="ds-kicker__line" />
                Frontend design system · 01
              </p>
              <h1 id="ds-intro-title">
                A clearer signal
                <br />
                <em>in every conversation.</em>
              </h1>
              <p className="ds-intro__description">
                A practical foundation for connected communication. Expressive
                enough to feel distinct; calm enough to let the message lead.
              </p>
              <a className="ds-scroll-link" href="#tokens">
                Explore the system
                <ArrowDown aria-hidden="true" size={16} />
              </a>
            </div>
            <div
              aria-label="Communication channel system diagram"
              className="ds-channel-orbit"
              role="img"
            >
              <div className="ds-channel-orbit__core">
                <span>OPV</span>
                <span>CONNECT</span>
              </div>
              {channelItems.map(({ icon: ChannelIcon, name }, index) => (
                <div
                  className={`ds-channel ds-channel--${index + 1}`}
                  key={name}
                >
                  <ChannelIcon aria-hidden="true" size={18} />
                  <span>{name}</span>
                </div>
              ))}
              <span aria-hidden="true" className="ds-channel-orbit__ring" />
            </div>
          </Container>
          <div aria-hidden="true" className="ds-intro__index">
            01 — 05
          </div>
        </section>
      </div>

      <Section aria-labelledby="tokens-heading" id="tokens">
        <Container>
          <SectionHeading
            description="A semantic palette, tuned for quiet clarity and useful contrast. Components reference the same small set of roles rather than inventing new shades."
            eyebrow="01 / Foundations"
            id="tokens-heading"
            title="Color, with a clear purpose."
          />
          <div className="ds-color-groups">
            {["Brand", "Surface", "Text", "State"].map((group) => (
              <div className="ds-color-group" key={group}>
                <h3>{group}</h3>
                <div className="ds-swatch-row">
                  {colors
                    .filter((color) => color.group === group)
                    .map((color) => (
                      <div className="ds-swatch" key={color.token}>
                        <span
                          aria-label={`${color.name} color sample`}
                          className="ds-swatch__sample"
                          style={{ backgroundColor: `var(${color.token})` }}
                        />
                        <span className="ds-swatch__name">{color.name}</span>
                        <code>{color.hex}</code>
                      </div>
                    ))}
                </div>
              </div>
            ))}
          </div>
          <div className="ds-gradient-row">
            <div className="ds-gradient ds-gradient--brand">
              <span>Brand gradient</span>
              <code>--gradient-brand</code>
            </div>
            <div className="ds-gradient ds-gradient--deep">
              <span>Deep gradient</span>
              <code>--gradient-deep</code>
            </div>
            <div className="ds-gradient ds-gradient--wash">
              <span>Soft wash</span>
              <code>--gradient-wash</code>
            </div>
          </div>
        </Container>
      </Section>

      <Section
        aria-labelledby="type-heading"
        className="ds-type-section"
        id="type"
      >
        <Container>
          <SectionHeading
            description="Manrope brings a little character to display moments; Inter keeps product language crisp and familiar."
            eyebrow="02 / Typography"
            id="type-heading"
            title="A voice that stays legible."
          />
          <div className="ds-type-specimen">
            {typography.map((type, index) => (
              <div className="ds-type-row" key={type.name}>
                <span className="ds-type-row__label">
                  {type.name}
                  <small>
                    {index === 0
                      ? "Manrope · 700"
                      : `${index < 2 ? "Manrope" : "Inter"} · 600`}
                  </small>
                </span>
                <p
                  className={
                    index === 0 ? "ds-type-row__display" : "ds-type-row__sample"
                  }
                  style={{ fontSize: type.size }}
                >
                  {type.sample}
                </p>
              </div>
            ))}
            <div className="ds-type-extras">
              <p>
                <strong>Large body</strong> — A well-placed message can turn a
                small moment into a meaningful connection.
              </p>
              <p>
                <strong>Standard body</strong> — Thoughtful language makes
                complex communication easier to act on.
              </p>
              <p className="ds-type-extras__small">
                <strong>Small text / Caption</strong> — Keep supporting details
                comfortably readable, never below 12px.
              </p>
              <p className="ds-type-extras__italic">
                <em>Italic emphasis</em> adds a human note without competing
                with the message.
              </p>
            </div>
          </div>
        </Container>
      </Section>

      <Section aria-labelledby="components-heading" id="components">
        <Container>
          <SectionHeading
            description="Native controls first. Shared variants and sizes keep interaction predictable across future pages."
            eyebrow="03 / Components"
            id="components-heading"
            title="Useful pieces, not a new framework."
          />
          <div className="ds-component-layout">
            <div className="ds-component-main">
              <div className="ds-component-block">
                <div className="ds-component-block__heading">
                  <h3>Buttons</h3>
                  <p>Five tones · three sizes · 44px minimum target</p>
                </div>
                <div className="ds-button-table">
                  {buttonVariants.map((variant) => (
                    <div className="ds-button-row" key={variant}>
                      <span>{variant[0].toUpperCase() + variant.slice(1)}</span>
                      <div className="ds-button-row__examples">
                        <Button
                          size="sm"
                          variant={variant}
                          leadingIcon={<Zap size={16} />}
                        >
                          Small
                        </Button>
                        <Button
                          size="md"
                          trailingIcon={<ArrowRight size={16} />}
                          variant={variant}
                        >
                          Standard
                        </Button>
                        <Button size="lg" variant={variant}>
                          Large
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
                <div className="ds-state-row">
                  <Button loading>Saving changes</Button>
                  <Button disabled variant="secondary">
                    Unavailable
                  </Button>
                  <LinkButton
                    href="#motion"
                    trailingIcon={<ArrowRight size={16} />}
                    variant="outline"
                  >
                    See motion
                  </LinkButton>
                  <IconButton
                    aria-label="Open notifications"
                    icon={<Bell size={18} />}
                    variant="ghost"
                  />
                  <IconButton
                    aria-label="Get help"
                    icon={<CircleHelp size={18} />}
                    variant="outline"
                  />
                </div>
              </div>
              <div className="ds-component-block ds-component-block--badges">
                <div className="ds-component-block__heading">
                  <h3>Badges & states</h3>
                  <p>Compact labels with semantic color, never color alone.</p>
                </div>
                <div className="ds-badge-row">
                  <Badge variant="neutral">Neutral</Badge>
                  <Badge icon={<Sparkles size={14} />} variant="brand">
                    Featured
                  </Badge>
                  <Badge icon={<Check size={14} />} variant="success">
                    Connected
                  </Badge>
                  <Badge variant="warning">Review needed</Badge>
                  <Badge variant="error">Action required</Badge>
                </div>
              </div>
            </div>
            <aside
              aria-label="Elevation and corner tokens"
              className="ds-elevation"
            >
              <div className="ds-component-block__heading">
                <h3>Surface & depth</h3>
                <p>Use elevation to clarify hierarchy, not decorate.</p>
              </div>
              <div className="ds-elevation__samples">
                <div className="ds-elevation__sample ds-elevation__sample--soft">
                  <span>Soft</span>
                  <code>--shadow-soft</code>
                </div>
                <div className="ds-elevation__sample ds-elevation__sample--raised">
                  <span>Raised</span>
                  <code>--shadow-raised</code>
                </div>
                <div className="ds-elevation__sample ds-elevation__sample--focus">
                  <span>Focus</span>
                  <code>--shadow-focus</code>
                </div>
              </div>
              <div className="ds-radius-row">
                <span className="ds-radius ds-radius--control">Control</span>
                <span className="ds-radius ds-radius--card">Card</span>
                <span className="ds-radius ds-radius--panel">Panel</span>
                <span className="ds-radius ds-radius--pill">Pill</span>
              </div>
            </aside>
          </div>
        </Container>
      </Section>

      <Section
        aria-labelledby="motion-heading"
        className="ds-motion-section"
        id="motion"
      >
        <Container>
          <SectionHeading
            description="Small, purposeful movement helps a state read clearly. No scroll hijacking, and every demo can be paused."
            eyebrow="04 / Motion"
            id="motion-heading"
            title="Motion with a reason."
          />
          <MotionPlayground />
        </Container>
      </Section>

      <Section aria-labelledby="layout-heading" className="ds-layout-section">
        <Container>
          <SectionHeading
            description="A centered 1280px content width, responsive gutters, and fluid section rhythm make space for the message on every screen."
            eyebrow="05 / Layout"
            id="layout-heading"
            title="Room to breathe, at every size."
          />
          <div className="ds-layout-specimen">
            <div className="ds-layout-measure">
              <span>Content width · 1280px max</span>
              <div className="ds-measure-line">
                <span />
              </div>
              <div className="ds-layout-box">
                <div className="ds-layout-box__inner">
                  <span>Centered content</span>
                  <span>Responsive gutter</span>
                </div>
              </div>
            </div>
            <div className="ds-layout-steps">
              <p>Scale checkpoints</p>
              {["360", "390", "768", "1024", "1280", "1440", "1920"].map(
                (width) => (
                  <span key={width}>{width}px</span>
                ),
              )}
            </div>
          </div>
          <div className="ds-token-strip">
            <span>
              <i className="ds-token-dot ds-token-dot--spacing" />
              Section space <code>clamp(4rem, 8vw, 7.5rem)</code>
            </span>
            <span>
              <i className="ds-token-dot ds-token-dot--layer" />
              Layers <code>base · sticky · overlay · toast</code>
            </span>
            <span>
              <i className="ds-token-dot ds-token-dot--timing" />
              Easing <code>standard · emphasis</code>
            </span>
            <span>
              <i className="ds-token-dot ds-token-dot--motion" />
              Durations <code>fast · standard · emphasis</code>
            </span>
          </div>
          <div
            aria-label="Spacing token examples"
            className="ds-spacing-examples"
            role="group"
          >
            {[1, 2, 3, 4, 6, 8, 12, 16].map((step) => (
              <div className="ds-spacing-example" key={step}>
                <span>{step * 4}px</span>
                <i
                  aria-hidden="true"
                  style={{ width: `var(--space-${step})` }}
                />
              </div>
            ))}
            <span className="ds-spacing-examples__label">
              Base rhythm · 4px
            </span>
          </div>
        </Container>
      </Section>

      <footer className="ds-footer">
        <Container className="ds-footer__inner">
          <span>
            OPV AI Connect <span aria-hidden="true">·</span> Design system
          </span>
          <a href="#top">
            Back to top <ChevronRight aria-hidden="true" size={16} />
          </a>
        </Container>
      </footer>
    </main>
  );
}
