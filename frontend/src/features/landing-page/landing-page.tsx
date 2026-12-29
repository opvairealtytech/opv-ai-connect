import {
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Check,
  ChevronDown,
  Code2,
  Database,
  Inbox,
  Layers3,
  LockKeyhole,
  Mail,
  MessageCircle,
  Mic,
  Network,
  Phone,
  Play,
  Plus,
  Search,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Workflow,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { JourneyDemo } from "./journey-demo";
import "./landing-page.css";

const channels = [
  { icon: MessageCircle, title: "WhatsApp", detail: "Business messaging" },
  { icon: Mic, title: "AI Voice", detail: "Conversational AI" },
  { icon: Mail, title: "SMS / RCS", detail: "Intelligent messaging" },
  { icon: Mail, title: "Email", detail: "Lifecycle engagement" },
  { icon: Workflow, title: "Automation", detail: "Connected workflows" },
  { icon: Code2, title: "API", detail: "Developer integrations" },
];

const capabilities = [
  {
    icon: Mail,
    title: "SMS & RCS",
    description:
      "Reach customers with timely notifications and rich messaging.",
  },
  {
    icon: Mail,
    title: "Email Automation",
    description:
      "Create relevant, timely email journeys for every customer stage.",
  },
  {
    icon: Inbox,
    title: "Unified Inbox",
    description:
      "Bring conversations, context and team collaboration together.",
  },
  {
    icon: BarChart3,
    title: "Communication Analytics",
    description:
      "Understand engagement, delivery and customer journey outcomes.",
  },
  {
    icon: Layers3,
    title: "Multi-Tenant CPaaS",
    description: "Create separate workspaces for teams, brands and businesses.",
  },
  {
    icon: Code2,
    title: "API & Integrations",
    description:
      "Connect communication workflows with the applications you use.",
  },
];

const architectureBenefits = [
  {
    icon: Layers3,
    title: "Multi-tenant workspaces",
    description:
      "Designed around distinct business contexts and centralized administration.",
  },
  {
    icon: LockKeyhole,
    title: "Access control",
    description:
      "Plan role-based permissions and workspace-level security policies.",
  },
  {
    icon: ShieldCheck,
    title: "Responsible communication",
    description:
      "Prioritize consent, channel policies and appropriate human review.",
  },
  {
    icon: BarChart3,
    title: "Unified intelligence",
    description:
      "Plan communication reporting across teams, channels and workflows.",
  },
];

const faqs = [
  {
    question: "What is OPV AI Connect?",
    answer:
      "OPV AI Connect is a planned communication and automation platform that brings customer conversations, channels and workflows together.",
  },
  {
    question: "Which communication channels will be supported?",
    answer:
      "The platform is planned to bring together WhatsApp Business, AI voice, SMS/RCS, email and integrations. Availability will be confirmed as the product develops.",
  },
  {
    question: "Can multiple businesses use one platform?",
    answer:
      "The platform is being designed for separate workspaces, with business context and access controls planned for each organization.",
  },
  {
    question: "Can I connect my existing CRM?",
    answer:
      "The integration layer is planned to support APIs and workflow connections. Specific CRM compatibility will be confirmed during consultation.",
  },
  {
    question: "How much does OPV AI Connect cost?",
    answer:
      "Plans and pricing are still being defined. Share your business requirements with the team to discuss the right fit.",
  },
  {
    question: "Are the interface and automations shown here live?",
    answer:
      "No. This page presents a design concept. Product capabilities, interface details and availability are subject to confirmation.",
  },
];

function BrandMark() {
  return (
    <Link
      aria-label="OPV AI Connect home"
      className="landing-brand"
      href="#top"
    >
      <span className="landing-brand__symbol">
        <Network aria-hidden="true" size={18} />
      </span>
      <span className="landing-brand__name">
        <strong>OPV AI</strong>
        <small>CONNECT</small>
      </span>
    </Link>
  );
}

function WorkspacePreview() {
  return (
    <div
      aria-label="Illustrative communication workspace"
      className="workspace"
      role="img"
    >
      <div className="workspace__topline">
        <span>
          <i /> CONNECT WORKSPACE
        </span>
        <span className="workspace__tag">Illustrative interface</span>
      </div>
      <div className="workspace__window">
        <div className="workspace__toolbar">
          <strong>
            <Network size={13} /> Connect <span>/ Workspace</span>
          </strong>
          <span className="workspace__toolbar-actions">
            <Search size={13} />
            <i>OP</i>
          </span>
        </div>
        <div className="workspace__body">
          <nav aria-label="Workspace preview">
            <span className="workspace__nav-active">
              <Inbox size={12} /> Inbox
            </span>
            <span>
              <MessageCircle size={12} /> Flows
            </span>
            <span>
              <Phone size={12} /> Voice
            </span>
            <span>
              <Network size={12} /> Contacts
            </span>
            <span>
              <BarChart3 size={12} /> Reports
            </span>
            <span>
              <SlidersHorizontal size={12} /> Settings
            </span>
          </nav>
          <div className="workspace__conversation-list">
            <div className="workspace__list-heading">
              Conversations <small>Demo</small>
            </div>
            {[
              [
                "AS",
                "Aditi Sharma",
                "WhatsApp",
                "I've liked the schedule a property visit.",
              ],
              [
                "RM",
                "Rohan Mehta",
                "WhatsApp",
                "Please share the available appointment...",
              ],
              ["PR", "Priya Rao", "Email", "Could you send me more details?"],
            ].map(([initials, name, channel, message]) => (
              <div className="workspace__conversation" key={name}>
                <i>{initials}</i>
                <span>
                  <strong>{name}</strong>
                  <small>{channel}</small>
                  <em>{message}</em>
                </span>
                <small>Now</small>
              </div>
            ))}
          </div>
          <div className="workspace__chat">
            <div className="workspace__chat-title">
              <i>AS</i>
              <span>
                <strong>Aditi Sharma</strong>
                <small>WhatsApp</small>
              </span>
              <i className="workspace__online" />
            </div>
            <p className="workspace__bubble">
              I’d like to schedule a property visit.
            </p>
            <p className="workspace__bubble workspace__bubble--reply">
              Absolutely! Which day works best for you? <small>✓✓ 2m</small>
            </p>
            <div className="workspace__suggestion">
              <Sparkles size={12} />
              <span>
                Suggested next step<strong>Schedule visit</strong>
              </span>
            </div>
            <div className="workspace__reply">
              Reply in demo mode <Send size={12} />
            </div>
          </div>
        </div>
        <div className="workspace__status">
          <span>Simple workspace</span>
          <span>No messages are sent</span>
        </div>
      </div>
      <div className="workspace__automation">
        {[
          { icon: Zap, label: "Trigger" },
          { icon: Sparkles, label: "AI decision" },
          { icon: MessageCircle, label: "Engage" },
          { icon: Database, label: "Update CRM" },
        ].map(({ icon: StepIcon, label }, index) => (
          <div
            className={
              index === 1
                ? "workspace__step workspace__step--active"
                : "workspace__step"
            }
            key={label}
          >
            <StepIcon aria-hidden="true" size={15} />
            <span>{label}</span>
          </div>
        ))}
      </div>
      <p className="workspace__caption">
        <span>One conversation. A connected journey.</span>
        <span>OPV AI CONNECT</span>
      </p>
    </div>
  );
}

function ChannelStrip() {
  return (
    <section
      aria-label="Planned communication channels"
      className="channel-strip"
    >
      <p>One platform, connected across your communication channels.</p>
      <ul className="channel-strip__list">
        {channels.map(({ icon: Icon, title, detail }, index) => (
          <li key={title}>
            <span className={`channel-icon channel-icon--${index + 1}`}>
              <Icon aria-hidden="true" size={17} />
            </span>
            <span>
              <strong>{title}</strong>
              <small>{detail}</small>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PlatformCards() {
  return (
    <section
      aria-labelledby="platform-heading"
      className="landing-section platform-section"
      id="platform"
    >
      <div className="landing-container">
        <div className="section-heading section-heading--split">
          <div>
            <p className="eyebrow">
              <i /> THE CONNECT PLATFORM
            </p>
            <h2
              aria-label="Every conversation. One intelligent engine."
              id="platform-heading"
            >
              Every conversation.
              <br />
              One <span>intelligent engine.</span>
            </h2>
          </div>
          <p>
            Explore the planned capabilities that connect your customers, teams
            and business processes in a unified experience.
          </p>
        </div>
        <div className="feature-cards">
          <article className="feature-card feature-card--whatsapp">
            <div className="feature-card__icon">
              <MessageCircle size={19} />
            </div>
            <Plus aria-hidden="true" className="feature-card__plus" size={20} />
            <h3>WhatsApp Business API</h3>
            <p>Conversation-led engagement, campaigns and customer support.</p>
            <div className="mini-inbox">
              <div>
                <i>
                  <Network size={11} />
                </i>
                <span>
                  <b>Business workspace</b>
                  <small>Illustrative conversation</small>
                </span>
                <MessageCircle size={13} />
              </div>
              <p>Hi! I’d like to know more about your services.</p>
              <p className="mini-inbox__reply">
                Hello! We’d be happy to help. How can we assist?
              </p>
              <div className="mini-inbox__buttons">
                <span>View solutions</span>
                <span>Talk to team</span>
              </div>
            </div>
          </article>
          <article className="feature-card feature-card--voice">
            <div className="feature-card__icon">
              <Mic size={19} />
            </div>
            <Plus aria-hidden="true" className="feature-card__plus" size={20} />
            <h3>AI Voice Agents</h3>
            <p>Design more responsive, context-aware conversations.</p>
            <div className="voice-demo">
              <div className="voice-demo__label">
                <span>
                  <Mic size={14} />
                </span>
                <b>AI Voice concept</b>
                <small>Illustrative visualization</small>
              </div>
              <div aria-hidden="true" className="voice-demo__wave">
                {Array.from({ length: 28 }, (_, i) => (
                  <i key={i} style={{ height: `${12 + ((i * 17) % 29)}px` }} />
                ))}
              </div>
              <div className="voice-demo__play">
                <Play size={11} /> Simulate voice activity
              </div>
            </div>
          </article>
          <article className="feature-card feature-card--workflow">
            <div className="feature-card__icon">
              <Workflow size={19} />
            </div>
            <Plus aria-hidden="true" className="feature-card__plus" size={20} />
            <h3>Workflow Automation</h3>
            <p>Coordinate customer actions across channels.</p>
            <div className="workflow-preview">
              <span>
                <Zap size={13} /> New enquiry
              </span>
              <span className="workflow-preview__active">
                <Sparkles size={13} /> AI decides next action
              </span>
              <span>
                <MessageCircle size={13} /> Engage customer
              </span>
            </div>
            <a href="#journeys">
              Explore workflow demo <ArrowRight size={13} />
            </a>
          </article>
        </div>
        <div className="capability-grid">
          {capabilities.map(({ icon: Icon, title, description }) => (
            <article className="capability-card" key={title}>
              <span>
                <Icon aria-hidden="true" size={17} />
              </span>
              <Plus
                aria-hidden="true"
                className="capability-card__plus"
                size={15}
              />
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

function ArchitecturePreview() {
  return (
    <div
      aria-label="Illustrative platform architecture concept"
      className="architecture"
      role="img"
    >
      <div className="architecture__title">
        <Network size={14} />
        <strong>OPV AI Connect architecture</strong>
        <small>Concept</small>
      </div>
      <div className="architecture__workspaces">
        {["Business A", "Business B", "Business C"].map((business) => (
          <div key={business}>
            <Network size={14} />
            <strong>{business}</strong>
          </div>
        ))}
      </div>
      <div className="architecture__engine">
        <Sparkles size={17} />
        <span>
          <strong>Unified automation engine</strong>
          <small>Orchestration · Context · Routing</small>
        </span>
      </div>
      <div className="architecture__channels">
        {[
          { icon: MessageCircle, label: "Messaging" },
          { icon: Mic, label: "Voice" },
          { icon: Mail, label: "Email" },
          { icon: Code2, label: "API" },
        ].map(({ icon: ChannelIcon, label }) => (
          <div key={label}>
            <ChannelIcon size={16} />
            <strong>{label}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}

function DeveloperCode() {
  return (
    <div
      aria-label="Illustrative API integration code, not a live endpoint"
      className="code-card"
      role="group"
    >
      <div className="code-card__header">
        <span>
          <Code2 size={13} /> workflows
        </span>
        <span className="code-card__copy">▣ Copy</span>
      </div>
      <pre>
        <code>
          <span className="code-comment">
            {"// Illustrative API design — not a live endpoint"}
          </span>
          {"\n"}await connect.workflows.trigger(&#123;{"\n"} workflow:{" "}
          <span className="code-string">&quot;lead-follow-up&quot;</span>,{"\n"}{" "}
          channel: <span className="code-string">&quot;whatsapp&quot;</span>,
          {"\n"} contact: customer.id,{"\n"} consent:{" "}
          <span className="code-boolean">true</span>
          {"\n"}&#125;);
        </code>
      </pre>
      <div className="code-card__footer">
        › &nbsp; Example syntax only · API specification to be confirmed
      </div>
    </div>
  );
}

export function LandingPage() {
  return (
    <main className="landing" id="top">
      <header className="landing-header">
        <div className="landing-container landing-header__inner">
          <BrandMark />
          <nav aria-label="Main navigation" className="landing-nav">
            <a href="#platform">Platform</a>
            <a href="#platform">Products</a>
            <a href="#journeys">Solutions</a>
            <a href="#developers">Developers</a>
            <a href="#enterprise">Enterprise</a>
          </nav>
          <div className="landing-header__actions">
            <Link className="landing-header__demo" href="/login">
              Login
            </Link>
            <Link
              className="button button--primary button--small"
              href="/register"
            >
              Register
            </Link>
          </div>
        </div>
      </header>

      <section aria-labelledby="hero-heading" className="hero">
        <div className="landing-container hero__layout">
          <div className="hero__copy">
            <p className="eyebrow">
              <i /> AI-POWERED COMMUNICATION &amp; AUTOMATION
            </p>
            <h1
              aria-label="Connect smarter. Automate everything."
              id="hero-heading"
            >
              Connect
              <br />
              smarter.
              <br />
              <span>Automate</span>
              <br />
              everything.
            </h1>
            <p className="hero__description">
              Bring every conversation, AI voice agent and business workflow
              together in one intelligent, multi-tenant communication platform.
            </p>
            <div className="hero__actions">
              <Link className="button button--primary" href="/register">
                Create account <ArrowRight size={15} />
              </Link>
              <a className="button button--secondary" href="#platform">
                <Play size={13} fill="currentColor" /> Explore platform
              </a>
            </div>
            <ul className="hero__proof">
              <li>
                <Check size={13} /> Omnichannel
              </li>
              <li>
                <Check size={13} /> AI-first
              </li>
              <li>
                <Check size={13} /> Multi-tenant
              </li>
            </ul>
          </div>
          <WorkspacePreview />
        </div>
      </section>

      <ChannelStrip />
      <PlatformCards />

      <section
        aria-labelledby="journey-heading"
        className="journeys"
        id="journeys"
      >
        <div className="landing-container">
          <div className="section-heading section-heading--split section-heading--light">
            <div>
              <p className="eyebrow">
                <i /> INTELLIGENT CUSTOMER JOURNEYS
              </p>
              <h2
                aria-label="From first conversation to the next action."
                id="journey-heading"
              >
                From first conversation
                <br />
                to <span>the next action.</span>
              </h2>
            </div>
            <p>
              Imagine a journey that connects every touchpoint. Explore how the
              same automation engine could adapt to different industries.
            </p>
          </div>
          <JourneyDemo />
          <ul className="journeys__proof">
            <li>
              <Check size={13} /> Human handover
            </li>
            <li>
              <Check size={13} /> Consent-aware journeys
            </li>
            <li>
              <Check size={13} /> Connected business context
            </li>
          </ul>
        </div>
      </section>

      <section
        aria-labelledby="enterprise-heading"
        className="enterprise"
        id="enterprise"
      >
        <div className="landing-container">
          <div className="section-heading section-heading--split">
            <div>
              <p className="eyebrow">
                <i /> BUILT FOR BUSINESSES
              </p>
              <h2
                aria-label="A platform designed for enterprise scale."
                id="enterprise-heading"
              >
                A platform designed
                <br />
                for <span>enterprise scale.</span>
              </h2>
            </div>
            <p>
              Our proposed platform architecture brings together workspace
              separation, communication orchestration and business controls.
            </p>
          </div>
          <div className="enterprise__layout">
            <ArchitecturePreview />
            <ul className="enterprise__benefits">
              {architectureBenefits.map(
                ({ icon: Icon, title, description }) => (
                  <li key={title}>
                    <span>
                      <Icon size={18} />
                    </span>
                    <div>
                      <strong>{title}</strong>
                      <p>{description}</p>
                    </div>
                  </li>
                ),
              )}
            </ul>
          </div>
        </div>
      </section>

      <section
        aria-labelledby="developers-heading"
        className="developers"
        id="developers"
      >
        <div className="landing-container developers__layout">
          <div>
            <p className="eyebrow">
              <i /> FOR DEVELOPERS
            </p>
            <h2
              aria-label="Connect with the systems you already use."
              id="developers-heading"
            >
              Connect with the
              <br />
              systems you <span>already use.</span>
            </h2>
            <p className="developers__description">
              Build communication into your own products and business workflows.
              The proposed integration layer includes APIs, webhooks and
              developer-friendly workspace controls.
            </p>
            <ul className="developers__list">
              <li>
                <Check size={14} /> API-first integration design
              </li>
              <li>
                <Check size={14} /> Event-based workflow orchestration
              </li>
              <li>
                <Check size={14} /> Connect with CRM and business systems
              </li>
            </ul>
            <a className="button button--primary" href="#contact">
              Discuss integrations <ArrowRight size={15} />
            </a>
          </div>
          <DeveloperCode />
        </div>
      </section>

      <section
        aria-labelledby="contact-heading"
        className="consultation"
        id="contact"
      >
        <div className="landing-container consultation__inner">
          <div>
            <p className="eyebrow">
              <i /> PLANS &amp; CONSULTATION
            </p>
            <h2
              aria-label="Built around your business requirements."
              id="contact-heading"
            >
              Built around your
              <br />
              business <span>requirements.</span>
            </h2>
            <p>
              Tell us about your communication channels, team size and
              automation goals. Pricing and production availability are to be
              confirmed.
            </p>
          </div>
          <a
            className="button button--primary"
            href="https://www.opvairealtytech.com"
            rel="noreferrer"
            target="_blank"
          >
            Discuss your requirements <ArrowUpRight size={15} />
          </a>
        </div>
      </section>

      <section aria-labelledby="faq-heading" className="faq">
        <div className="landing-container faq__layout">
          <div>
            <p className="eyebrow">
              <i /> QUESTIONS &amp; ANSWERS
            </p>
            <h2 aria-label="Good to know." id="faq-heading">
              Good to
              <br />
              <span>know.</span>
            </h2>
            <p>
              Understand the platform vision and what is being demonstrated.
            </p>
          </div>
          <div className="faq__items">
            {faqs.map(({ question, answer }) => (
              <details key={question}>
                <summary>
                  {question}
                  <ChevronDown aria-hidden="true" size={16} />
                </summary>
                <p>{answer}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <footer className="landing-footer">
        <div className="landing-footer__cta">
          <div className="landing-container landing-footer__cta-inner">
            <div>
              <p className="eyebrow eyebrow--light">
                <i /> OPV AI CONNECT
              </p>
              <h2 aria-label="One platform. Every conversation.">
                One platform.
                <br />
                Every conversation.
              </h2>
              <p>
                Explore the next generation of business communication with us.
              </p>
            </div>
            <Link className="button button--gold" href="/register">
              Create account <ArrowRight size={15} />
            </Link>
          </div>
        </div>
        <div className="landing-container landing-footer__main">
          <div className="landing-footer__brand">
            <BrandMark />
            <p>AI-powered communication and automation platform.</p>
            <p>
              A product of
              <br />
              <strong>OPV AI Realty Tech Private Limited</strong>
            </p>
            <a
              href="https://www.opvairealtytech.com"
              rel="noreferrer"
              target="_blank"
            >
              www.opvairealtytech.com <ArrowUpRight size={12} />
            </a>
          </div>
          <div className="landing-footer__column">
            <strong>Platform</strong>
            <a href="#platform">Products</a>
            <a href="#platform">Automation</a>
            <a href="#enterprise">Enterprise</a>
            <a href="#contact">Plans</a>
          </div>
          <div className="landing-footer__column">
            <strong>Resources</strong>
            <a href="#developers">Developers</a>
            <a href="#faq-heading">FAQs</a>
            <Link href="/register">Create account</Link>
          </div>
          <div className="landing-footer__column">
            <strong>Channels</strong>
            <a href="#platform">WhatsApp Business API</a>
            <a href="#platform">AI Voice Agents</a>
            <a href="#platform">Workflow Automation</a>
            <a href="#platform">SMS &amp; RCS</a>
          </div>
          <div className="landing-footer__legal">
            <span>© 2026 OPV AI Realty Tech Private Limited</span>
            <span>Interactive website concept · Not a live service</span>
          </div>
        </div>
      </footer>
    </main>
  );
}
