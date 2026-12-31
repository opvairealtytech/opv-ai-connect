"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Code2,
  CreditCard,
  Download,
  Filter,
  FileText,
  LayoutDashboard,
  LogOut,
  Mail,
  Menu,
  Megaphone,
  MessageCircle,
  Network,
  PhoneCall,
  RotateCcw,
  Search,
  ShieldCheck,
  Smartphone,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import { signOut } from "@/lib/redux/auth-slice";
import { AccountSecurityPanel } from "@/features/auth/account-security-panel";
import "./dashboard.css";

type ChannelId = "sms" | "whatsapp" | "email" | "agents" | "telephone";
type AnalysisPage = "dashboard" | "reports" | "logs" | "export";
type NumberPage = "numbers" | "requests" | "compliance";
type BroadcastPage = "broadcasts" | "templates";
type UtilityPage = "guide" | "developer" | "people" | "content" | "pricing";
type WorkspaceView =
  | { kind: "overview" }
  | { kind: "channels" }
  | { kind: "channel"; id: ChannelId; stage: "purpose" | "setup" }
  | { kind: "numbers"; page: NumberPage }
  | { kind: "broadcast"; page: BroadcastPage }
  | { kind: "analysis"; page: AnalysisPage }
  | { kind: "utility"; page: UtilityPage }
  | { kind: "account" };

type Channel = {
  id: ChannelId;
  name: string;
  shortName: string;
  description: string;
  icon: LucideIcon;
  color: string;
  useCases: { id: string; title: string; description: string }[];
  requirements: { title: string; description: string }[];
};

const channelList: Channel[] = [
  {
    id: "sms",
    name: "SMS",
    shortName: "SMS",
    description: "Send timely text messages to customers.",
    icon: Smartphone,
    color: "coral",
    useCases: [
      {
        id: "support",
        title: "Customer support",
        description: "Help customers with updates and answers.",
      },
      {
        id: "authentication",
        title: "Authentication",
        description: "Send one-time passcodes and alerts.",
      },
      {
        id: "marketing",
        title: "Marketing and campaigns",
        description: "Share offers and relevant announcements.",
      },
      {
        id: "transactions",
        title: "Transactions",
        description: "Confirm bookings, orders, and deliveries.",
      },
    ],
    requirements: [
      {
        title: "Choose a sender",
        description: "Select a sender ID or phone number for your messages.",
      },
      {
        title: "Prepare your messages",
        description: "Write clear, concise messages for each customer journey.",
      },
      {
        title: "Collect permission",
        description: "Message people who have agreed to receive SMS updates.",
      },
    ],
  },
  {
    id: "whatsapp",
    name: "WhatsApp",
    shortName: "WhatsApp",
    description:
      "Connect with customers in the WhatsApp conversations they use every day.",
    icon: MessageCircle,
    color: "green",
    useCases: [
      {
        id: "support",
        title: "Customer support",
        description: "Answer questions and support customer conversations.",
      },
      {
        id: "authentication",
        title: "Authentication",
        description: "Share one-time passwords and account alerts.",
      },
      {
        id: "marketing",
        title: "Marketing and campaigns",
        description: "Send helpful updates, offers, and announcements.",
      },
      {
        id: "marketplace",
        title: "App marketplace",
        description: "Connect WhatsApp with the tools your team uses.",
      },
      {
        id: "transactions",
        title: "Transactions",
        description: "Send booking, order, and delivery updates.",
      },
    ],
    requirements: [
      {
        title: "A business sender",
        description:
          "Register a business phone number and verify your business.",
      },
      {
        title: "Approved message templates",
        description:
          "Create templates for the messages you plan to send first.",
      },
      {
        title: "Customer opt-in",
        description:
          "Collect permission before starting business conversations.",
      },
    ],
  },
  {
    id: "email",
    name: "Email",
    shortName: "Email",
    description:
      "Reach customers with useful updates, newsletters, and replies.",
    icon: Mail,
    color: "blue",
    useCases: [
      {
        id: "support",
        title: "Customer support",
        description: "Manage helpful one-to-one customer replies.",
      },
      {
        id: "authentication",
        title: "Authentication",
        description: "Send account verification and security notices.",
      },
      {
        id: "marketing",
        title: "Marketing and campaigns",
        description: "Share newsletters and product announcements.",
      },
      {
        id: "transactions",
        title: "Transactions",
        description: "Send confirmations, receipts, and service updates.",
      },
    ],
    requirements: [
      {
        title: "A verified sender domain",
        description: "Verify your domain to improve deliverability and trust.",
      },
      {
        title: "A clear email template",
        description:
          "Prepare the content and sender details customers will see.",
      },
      {
        title: "A permission-based audience",
        description: "Send marketing email only to people who have opted in.",
      },
    ],
  },
  {
    id: "agents",
    name: "AI Agents",
    shortName: "AI Agents",
    description:
      "Build helpful AI assistants for common customer conversations.",
    icon: Bot,
    color: "violet",
    useCases: [
      {
        id: "support",
        title: "Customer support",
        description: "Answer common questions using your business knowledge.",
      },
      {
        id: "lead-follow-up",
        title: "Lead follow-up",
        description: "Help new enquiries find the right next step.",
      },
      {
        id: "transactions",
        title: "Appointment assistance",
        description: "Guide customers through booking and service updates.",
      },
    ],
    requirements: [
      {
        title: "Choose what the agent helps with",
        description: "Start with one clear task and a well-defined audience.",
      },
      {
        title: "Add trusted business information",
        description: "Prepare the answers, policies, and guidance it can use.",
      },
      {
        title: "Review and test responses",
        description: "Check example conversations before sharing an agent.",
      },
    ],
  },
  {
    id: "telephone",
    name: "Cloud Telephone",
    shortName: "Cloud Telephone",
    description:
      "Manage business calls and customer conversations in one place.",
    icon: PhoneCall,
    color: "amber",
    useCases: [
      {
        id: "support",
        title: "Customer support",
        description: "Route incoming customer calls to the right team.",
      },
      {
        id: "transactions",
        title: "Appointments and follow-up",
        description: "Handle booking calls and helpful callbacks.",
      },
    ],
    requirements: [
      {
        title: "Choose a business number",
        description: "Select a number that customers can use to reach you.",
      },
      {
        title: "Set up call routing",
        description: "Decide which team or person should receive each call.",
      },
      {
        title: "Test your call experience",
        description: "Review greetings, handoffs, and voicemail before launch.",
      },
    ],
  },
];

const channelById: Record<ChannelId, Channel> = {
  sms: channelList[0],
  whatsapp: channelList[1],
  email: channelList[2],
  agents: channelList[3],
  telephone: channelList[4],
};

const analysisItems: { id: AnalysisPage; label: string }[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "reports", label: "Reports" },
  { id: "logs", label: "Logs" },
  { id: "export", label: "Export" },
];

const utilityTitles: Record<UtilityPage, string> = {
  guide: "Guide",
  developer: "Developer tools",
  people: "People",
  content: "Content",
  pricing: "Pricing",
};

function NavigationButton({
  active,
  children,
  onClick,
}: {
  active: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      aria-current={active ? "page" : undefined}
      className={`workspace-nav__item${active ? " is-active" : ""}`}
      onClick={onClick}
      type="button"
    >
      {children}
    </button>
  );
}

function PageIntro({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="workspace-page-intro">
      <div>
        {eyebrow && <p className="workspace-eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action}
    </div>
  );
}

function OverviewView({
  setupCount,
  onNavigate,
  onOpenChannel,
}: {
  setupCount: number;
  onNavigate: (view: WorkspaceView) => void;
  onOpenChannel: (id: ChannelId) => void;
}) {
  return (
    <div className="workspace-page">
      <section
        aria-labelledby="getting-started-heading"
        className="welcome-panel"
      >
        <div className="welcome-panel__content">
          <span className="welcome-panel__icon">
            <MessageCircle aria-hidden="true" size={22} />
          </span>
          <p className="workspace-eyebrow">YOUR NEXT STEP</p>
          <h2 id="getting-started-heading">Connect your first channel</h2>
          <p>
            Choose how you want to reach customers. We’ll show you what you need
            before you start.
          </p>
          <button
            className="workspace-button workspace-button--primary"
            onClick={() => onNavigate({ kind: "channels" })}
            type="button"
          >
            Browse channels <ArrowRight aria-hidden="true" size={16} />
          </button>
        </div>
        <div
          className="welcome-panel__progress"
          aria-label="Channel setup progress"
          role="group"
        >
          <div className="welcome-panel__progress-ring">
            <strong>{setupCount}</strong>
            <span>of 5</span>
          </div>
          <p>setup guides started</p>
          <small>Live connections are not enabled in this prototype.</small>
        </div>
      </section>

      <section aria-label="Workspace shortcuts" className="workspace-shortcuts">
        <div className="workspace-section-heading">
          <div>
            <p className="workspace-eyebrow">QUICK ACTIONS</p>
            <h2>Shortcuts to important actions</h2>
          </div>
        </div>
        <div className="shortcut-grid">
          <ShortcutCard
            color="pink"
            description="Bring your customer list into one workspace."
            icon={Users}
            label="Import contacts"
            onClick={() => onNavigate({ kind: "utility", page: "people" })}
            action="Open People"
          />
          <ShortcutCard
            color="mint"
            description="Give teammates a place to work together."
            icon={Users}
            label="Invite your team"
            onClick={() => onNavigate({ kind: "utility", page: "people" })}
            action="View team tools"
          />
          <ShortcutCard
            color="peach"
            description="Compare plans and understand what is included."
            icon={CreditCard}
            label="Pricing"
            onClick={() => onNavigate({ kind: "utility", page: "pricing" })}
            action="View pricing"
          />
        </div>
      </section>

      <section
        aria-labelledby="your-channels-heading"
        className="workspace-section"
      >
        <div className="workspace-section-heading">
          <div>
            <p className="workspace-eyebrow">AVAILABLE SERVICES</p>
            <h2 id="your-channels-heading">Your channels</h2>
          </div>
          <button
            className="workspace-link-button"
            onClick={() => onNavigate({ kind: "channels" })}
            type="button"
          >
            See all channels <ArrowRight aria-hidden="true" size={15} />
          </button>
        </div>
        <div className="channel-quick-grid">
          {channelList.map((channel) => (
            <ChannelQuickCard
              channel={channel}
              key={channel.id}
              onClick={() => onOpenChannel(channel.id)}
            />
          ))}
        </div>
      </section>

      <section aria-label="Getting started steps" className="getting-started">
        <div className="getting-started__intro">
          <p className="workspace-eyebrow">GETTING STARTED</p>
          <h2>Three simple steps</h2>
          <p>Start small and build your workspace as you go.</p>
        </div>
        <ol className="getting-started__list">
          <li>
            <span>1</span>
            <div>
              <strong>Choose a channel</strong>
              <small>Pick the way your customers prefer to talk.</small>
            </div>
          </li>
          <li>
            <span>2</span>
            <div>
              <strong>Review the setup guide</strong>
              <small>See the things you’ll need before connecting.</small>
            </div>
          </li>
          <li>
            <span>3</span>
            <div>
              <strong>Bring your team in</strong>
              <small>Invite people when you’re ready to collaborate.</small>
            </div>
          </li>
        </ol>
      </section>
    </div>
  );
}

function ShortcutCard({
  color,
  description,
  icon: Icon,
  label,
  onClick,
  action,
}: {
  color: string;
  description: string;
  icon: LucideIcon;
  label: string;
  onClick: () => void;
  action: string;
}) {
  return (
    <button className="shortcut-card" onClick={onClick} type="button">
      <span className={`shortcut-card__icon shortcut-card__icon--${color}`}>
        <Icon aria-hidden="true" size={19} />
      </span>
      <span className="shortcut-card__body">
        <strong>{label}</strong>
        <small>{description}</small>
        <span className="shortcut-card__action">
          {action} <ArrowRight aria-hidden="true" size={14} />
        </span>
      </span>
    </button>
  );
}

function ChannelQuickCard({
  channel,
  onClick,
}: {
  channel: Channel;
  onClick: () => void;
}) {
  const Icon = channel.icon;

  return (
    <button className="channel-quick-card" onClick={onClick} type="button">
      <span
        className={`channel-icon channel-icon--${channel.color}`}
        aria-hidden="true"
      >
        <Icon size={20} />
      </span>
      <span>{channel.name}</span>
      <ChevronRight
        aria-hidden="true"
        className="channel-quick-card__arrow"
        size={16}
      />
    </button>
  );
}

function ChannelsView({
  startedChannels,
  onOpenChannel,
}: {
  startedChannels: ChannelId[];
  onOpenChannel: (id: ChannelId) => void;
}) {
  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="COMMUNICATION CHANNELS"
        title="Channels"
        description="Choose the ways you want to connect with your customers."
        action={
          <span className="workspace-count-pill">5 channels available</span>
        }
      />
      <div className="workspace-info-banner" role="note">
        <ShieldCheck aria-hidden="true" size={19} />
        <p>
          <strong>Simple setup, one step at a time</strong>
          <span>
            Browse a channel to see its use cases and setup checklist. These
            guides are previews; no service is connected yet.
          </span>
        </p>
      </div>
      <div
        aria-label="Available channels"
        className="channels-directory"
        role="group"
      >
        {channelList.map((channel) => {
          const Icon = channel.icon;
          const hasStarted = startedChannels.includes(channel.id);

          return (
            <button
              className="channel-card"
              key={channel.id}
              onClick={() => onOpenChannel(channel.id)}
              type="button"
            >
              <span className="channel-card__top">
                <span
                  className={`channel-icon channel-icon--${channel.color}`}
                  aria-hidden="true"
                >
                  <Icon size={21} />
                </span>
                <span
                  className={`channel-status${hasStarted ? " channel-status--started" : ""}`}
                >
                  {hasStarted ? "Setup started" : "Available"}
                </span>
              </span>
              <strong>{channel.name}</strong>
              <span className="channel-card__description">
                {channel.description}
              </span>
              <span className="channel-card__action">
                {hasStarted ? "Continue setup" : "Explore channel"}
                <ArrowRight aria-hidden="true" size={15} />
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function ChannelSetupView({
  channel,
  stage,
  selectedUseCase,
  started,
  onSelectUseCase,
  onBack,
  onNext,
  onStartSetup,
}: {
  channel: Channel;
  stage: "purpose" | "setup";
  selectedUseCase: string;
  started: boolean;
  onSelectUseCase: (id: string) => void;
  onBack: () => void;
  onNext: () => void;
  onStartSetup: () => void;
}) {
  const Icon = channel.icon;
  const selectedCase =
    channel.useCases.find((useCase) => useCase.id === selectedUseCase) ??
    channel.useCases[0];
  const taskIcons = [ShieldCheck, FileText, Users];

  return (
    <div className="workspace-page">
      <button className="workspace-back-link" onClick={onBack} type="button">
        <ChevronRight
          aria-hidden="true"
          className="workspace-back-link__icon"
          size={15}
        />
        All channels
      </button>

      <PageIntro
        eyebrow="CHANNEL SETUP GUIDE"
        title={`Set up ${channel.name}`}
        description={channel.description}
        action={
          <span className="channel-header-icon">
            <Icon aria-hidden="true" size={23} />
          </span>
        }
      />

      <div aria-label="Channel setup progress" className="setup-stepper">
        <span className={stage === "purpose" ? "is-current" : "is-complete"}>
          <i>
            {stage === "setup" ? <Check aria-hidden="true" size={13} /> : "1"}
          </i>
          Choose a use
        </span>
        <span className="setup-stepper__line" />
        <span className={stage === "setup" ? "is-current" : ""}>
          <i>2</i>
          What you need
        </span>
      </div>

      {stage === "purpose" ? (
        <section aria-labelledby="use-case-heading" className="setup-panel">
          <div className="setup-panel__heading">
            <div>
              <p className="workspace-eyebrow">STEP 1</p>
              <h2 id="use-case-heading">
                What would you like to do with {channel.name}?
              </h2>
              <p>Choose the closest match. You can change this later.</p>
            </div>
          </div>
          <div className="use-case-grid">
            {channel.useCases.map((useCase) => (
              <button
                aria-pressed={selectedUseCase === useCase.id}
                className={`use-case-card${selectedUseCase === useCase.id ? " is-selected" : ""}`}
                key={useCase.id}
                onClick={() => onSelectUseCase(useCase.id)}
                type="button"
              >
                <span className="use-case-card__icon">
                  {selectedUseCase === useCase.id ? (
                    <Check aria-hidden="true" size={19} />
                  ) : (
                    <ArrowRight aria-hidden="true" size={18} />
                  )}
                </span>
                <span>
                  <strong>{useCase.title}</strong>
                  <small>{useCase.description}</small>
                </span>
              </button>
            ))}
          </div>
          <div className="setup-panel__footer">
            <span>Selected: {selectedCase.title}</span>
            <button
              className="workspace-button workspace-button--primary"
              onClick={onNext}
              type="button"
            >
              Next <ArrowRight aria-hidden="true" size={16} />
            </button>
          </div>
        </section>
      ) : (
        <section aria-labelledby="requirements-heading" className="setup-panel">
          <div className="setup-panel__heading">
            <div>
              <p className="workspace-eyebrow">STEP 2 · {selectedCase.title}</p>
              <h2 id="requirements-heading">What you need before you start</h2>
              <p>Prepare these three things to make setup straightforward.</p>
            </div>
            <span className="workspace-count-pill">3 simple steps</span>
          </div>
          <div className="requirement-grid">
            {channel.requirements.map((requirement, index) => {
              const TaskIcon = taskIcons[index];

              return (
                <article className="requirement-card" key={requirement.title}>
                  <span className="requirement-card__number">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="requirement-card__icon">
                    <TaskIcon aria-hidden="true" size={19} />
                  </span>
                  <h3>{requirement.title}</h3>
                  <p>{requirement.description}</p>
                  <span className="requirement-card__hint">
                    Get this ready before connecting
                  </span>
                </article>
              );
            })}
          </div>
          <div className="setup-disclaimer" role="note">
            <CircleHelp aria-hidden="true" size={17} />
            This is a setup preview. Connecting providers and sending messages
            are not available yet.
          </div>
          <div className="setup-panel__footer">
            <button
              className="workspace-button workspace-button--secondary"
              onClick={onBack}
              type="button"
            >
              Back
            </button>
            <button
              className="workspace-button workspace-button--primary"
              onClick={onStartSetup}
              type="button"
            >
              {started ? "Add to setup list" : "Get set up"}
              <ArrowRight aria-hidden="true" size={16} />
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

const gettingStartedSteps = [
  {
    title: "Send your first test message",
    description:
      "See how a WhatsApp message looks before you start a real conversation.",
    details:
      "A real test message needs a verified sender and a provider connection. Neither is active in this preview.",
    action: "Review WhatsApp setup",
    view: {
      kind: "channel",
      id: "whatsapp",
      stage: "purpose",
    } satisfies WorkspaceView,
  },
  {
    title: "Register your WhatsApp sender",
    description:
      "Use a business phone number and verify that it belongs to your organization.",
    details:
      "Prepare a number that can receive a verification code. Number registration is not available in this preview.",
    action: "View number options",
    view: { kind: "numbers", page: "numbers" } satisfies WorkspaceView,
  },
  {
    title: "Create a message template",
    description:
      "Prepare messages that can be reviewed and approved for your use case.",
    details:
      "Templates help customers understand why you are contacting them. Template creation is not connected yet.",
    action: "Open templates",
    view: {
      kind: "broadcast",
      page: "templates",
    } satisfies WorkspaceView,
  },
  {
    title: "Plan your first broadcast",
    description:
      "Choose an audience and send useful updates to people who opted in.",
    details:
      "Always collect customer permission and follow the messaging policies for your region.",
    action: "View broadcasts",
    view: {
      kind: "broadcast",
      page: "broadcasts",
    } satisfies WorkspaceView,
  },
];

function GuideView({
  onNavigate,
}: {
  onNavigate: (view: WorkspaceView) => void;
}) {
  const [expandedStep, setExpandedStep] = useState(0);
  const [reviewedSteps, setReviewedSteps] = useState<number[]>([]);

  function toggleReviewed(index: number) {
    setReviewedSteps((current) =>
      current.includes(index)
        ? current.filter((step) => step !== index)
        : [...current, index],
    );
  }

  return (
    <div className="workspace-page guide-page">
      <div className="guide-page__header">
        <div>
          <p className="workspace-eyebrow">GUIDE</p>
          <h1>Getting started as a business user</h1>
        </div>
        <span className="guide-role-pill">
          <Users aria-hidden="true" size={15} />
          Business user
        </span>
      </div>

      <div className="guide-channel-row">
        <span className="guide-channel-pill">
          <MessageCircle aria-hidden="true" size={15} />
          WhatsApp
        </span>
        <button
          className="workspace-button workspace-button--secondary"
          onClick={() => onNavigate({ kind: "channels" })}
          type="button"
        >
          <span aria-hidden="true">+</span> Add channel
        </button>
      </div>

      <div className="workspace-info-banner guide-preview-banner" role="note">
        <CircleHelp aria-hidden="true" size={18} />
        <p>
          <strong>Preview mode</strong>
          <span>
            WhatsApp trial status, free message balance, and live sending are
            not connected in this workspace.
          </span>
        </p>
      </div>

      <section
        aria-labelledby="guide-steps-heading"
        className="guide-checklist"
      >
        <div className="guide-checklist__header">
          <div>
            <p className="workspace-eyebrow">WHATSAPP QUICK START</p>
            <h2 id="guide-steps-heading">
              Take your first steps with WhatsApp
            </h2>
          </div>
          <span className="guide-checklist__count">
            {reviewedSteps.length}/{gettingStartedSteps.length} reviewed
          </span>
        </div>
        <div className="guide-steps">
          {gettingStartedSteps.map((step, index) => {
            const isExpanded = expandedStep === index;
            const isReviewed = reviewedSteps.includes(index);

            return (
              <article
                className={`guide-step${isExpanded ? " is-expanded" : ""}`}
                key={step.title}
              >
                <div className="guide-step__heading">
                  <button
                    aria-expanded={isExpanded}
                    className="guide-step__toggle"
                    onClick={() => setExpandedStep(isExpanded ? -1 : index)}
                    type="button"
                  >
                    <span
                      className={`guide-step__number${isReviewed ? " is-reviewed" : ""}`}
                    >
                      {isReviewed ? (
                        <Check aria-hidden="true" size={15} />
                      ) : (
                        index + 1
                      )}
                    </span>
                    <span>
                      <strong>{step.title}</strong>
                      <small>{step.description}</small>
                    </span>
                  </button>
                  <button
                    aria-pressed={isReviewed}
                    className="guide-step__review"
                    onClick={() => toggleReviewed(index)}
                    type="button"
                  >
                    {isReviewed ? "Reviewed" : "Mark reviewed"}
                  </button>
                </div>
                {isExpanded && (
                  <div className="guide-step__details">
                    <p>{step.details}</p>
                    <button
                      className="workspace-link-button"
                      onClick={() => onNavigate(step.view)}
                      type="button"
                    >
                      {step.action} <ArrowRight aria-hidden="true" size={14} />
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </section>
    </div>
  );
}

function NumbersView({
  page,
  onNavigate,
  onNotify,
}: {
  page: "numbers" | "requests";
  onNavigate: (view: WorkspaceView) => void;
  onNotify: (message: string) => void;
}) {
  const [numberType, setNumberType] = useState("All");
  const [search, setSearch] = useState("");

  if (page === "requests") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="CHANNELS AND NUMBERS"
          title="My requests"
          description="Track number purchases and sender requests in one place."
          action={
            <button
              className="workspace-button workspace-button--primary"
              onClick={() =>
                onNotify(
                  "Number requests are not connected in this prototype. No request was created.",
                )
              }
              type="button"
            >
              Request a number
            </button>
          }
        />
        <NumberTabs page={page} onNavigate={onNavigate} />
        <div className="number-empty">
          <span className="empty-panel__icon">
            <PhoneCall aria-hidden="true" size={22} />
          </span>
          <h2>No requests yet</h2>
          <p>
            When you request a number, you can follow its status here. Requests
            are not submitted from this preview.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="CHANNELS AND NUMBERS"
        title="Numbers"
        description="Manage phone numbers used to send and receive communications."
        action={
          <button
            className="workspace-link-button number-learn-link"
            onClick={() =>
              onNotify(
                "Number requirements vary by country. Live number guidance will be available when providers are connected.",
              )
            }
            type="button"
          >
            Learn about numbers <ArrowRight aria-hidden="true" size={14} />
          </button>
        }
      />
      <NumberTabs page={page} onNavigate={onNavigate} />
      <div className="number-actions">
        <div>
          <h2>My numbers</h2>
          <p>Numbers connected to your workspace will be listed here.</p>
        </div>
        <div>
          <button
            className="workspace-button workspace-button--secondary"
            onClick={() =>
              onNotify(
                "Bring your own number is not connected yet. No number was added.",
              )
            }
            type="button"
          >
            Bring your own number
          </button>
          <button
            className="workspace-button workspace-button--primary"
            onClick={() =>
              onNotify(
                "Number purchasing is not connected in this preview. No charges or requests were made.",
              )
            }
            type="button"
          >
            Buy number
          </button>
        </div>
      </div>
      <div className="numbers-toolbar">
        <div aria-label="Filter numbers by type" className="number-type-tabs">
          {["All", "10DLC and VLN", "Short code"].map((filter) => (
            <button
              aria-pressed={numberType === filter}
              className={numberType === filter ? "is-selected" : ""}
              key={filter}
              onClick={() => setNumberType(filter)}
              type="button"
            >
              {filter}
            </button>
          ))}
        </div>
        <label className="workspace-search">
          <Search aria-hidden="true" size={16} />
          <input
            aria-label="Search numbers"
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search numbers"
            value={search}
          />
        </label>
      </div>
      <div className="workspace-table-wrap">
        <table className="workspace-table">
          <thead>
            <tr>
              <th scope="col">Number</th>
              <th scope="col">Country</th>
              <th scope="col">Type</th>
              <th scope="col">Capabilities</th>
              <th scope="col">Monthly fee</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td colSpan={6}>
                <div className="table-empty">
                  <span className="empty-panel__icon">
                    <PhoneCall aria-hidden="true" size={21} />
                  </span>
                  <h3>
                    {search ? "No matching numbers" : "No numbers added yet"}
                  </h3>
                  <p>
                    {search
                      ? "Try another search or clear the search field."
                      : "Add a business number to start receiving or sending communications."}
                  </p>
                  {search && (
                    <button
                      className="workspace-link-button"
                      onClick={() => setSearch("")}
                      type="button"
                    >
                      Clear search
                    </button>
                  )}
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="table-count">Showing 0 numbers</p>
    </div>
  );
}

function NumberTabs({
  page,
  onNavigate,
}: {
  page: "numbers" | "requests";
  onNavigate: (view: WorkspaceView) => void;
}) {
  return (
    <div aria-label="Phone number sections" className="number-tabs">
      <button
        aria-current={page === "numbers" ? "page" : undefined}
        className={page === "numbers" ? "is-active" : ""}
        onClick={() => onNavigate({ kind: "numbers", page: "numbers" })}
        type="button"
      >
        My numbers
      </button>
      <button
        aria-current={page === "requests" ? "page" : undefined}
        className={page === "requests" ? "is-active" : ""}
        onClick={() => onNavigate({ kind: "numbers", page: "requests" })}
        type="button"
      >
        My requests
      </button>
    </div>
  );
}

function ToolsComplianceView({
  onNotify,
}: {
  onNotify: (message: string) => void;
}) {
  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="CHANNELS AND NUMBERS"
        title="Tools and Compliance"
        description="Review the basics that help keep business messaging reliable and respectful."
      />
      <div className="compliance-note" role="note">
        <ShieldCheck aria-hidden="true" size={19} />
        <p>
          <strong>Use these as preparation guides</strong>
          <span>
            Requirements can vary by channel and country. This preview does not
            provide legal advice or submit registrations.
          </span>
        </p>
      </div>
      <div className="tool-grid">
        <UtilityCard
          icon={PhoneCall}
          title="Sender verification"
          description="Know what business details you may need before registering a sender."
          action="View guide"
          onClick={() =>
            onNotify(
              "Sender registration guidance is shown in each channel setup checklist.",
            )
          }
        />
        <UtilityCard
          icon={Users}
          title="Customer consent"
          description="Plan how customers choose to receive messages and updates."
          action="View guide"
          onClick={() =>
            onNotify(
              "Consent practices depend on your channel, location, and use case.",
            )
          }
        />
        <UtilityCard
          icon={FileText}
          title="Messaging policies"
          description="Review message quality, opt-out, and channel policy basics."
          action="View guide"
          onClick={() =>
            onNotify(
              "Policy resources will be linked when provider integrations are available.",
            )
          }
        />
      </div>
    </div>
  );
}

function BroadcastView({
  page,
  onNotify,
}: {
  page: BroadcastPage;
  onNotify: (message: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [channelFilter, setChannelFilter] = useState("All channels");
  const [statusFilter, setStatusFilter] = useState("Any status");

  if (page === "templates") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="BROADCAST"
          title="Templates"
          description="Reusable messages for a specific channel and customer use case."
          action={
            <button
              className="workspace-button workspace-button--primary"
              onClick={() =>
                onNotify(
                  "Template creation is not connected in this prototype.",
                )
              }
              type="button"
            >
              Create template
            </button>
          }
        />
        <div className="template-info-card">
          <span className="template-info-card__icon">
            <MessageCircle aria-hidden="true" size={21} />
          </span>
          <div>
            <strong>Broadcast templates</strong>
            <p>Pre-saved messages organized by communication channel.</p>
          </div>
          <span className="workspace-count-pill">Preview</span>
        </div>
        <label className="workspace-search workspace-search--wide">
          <Search aria-hidden="true" size={16} />
          <input
            aria-label="Search templates"
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by template name"
            value={search}
          />
        </label>
        <div className="empty-panel empty-panel--large">
          <span className="empty-panel__icon">
            <FileText aria-hidden="true" size={22} />
          </span>
          <h2>{search ? "No matching templates" : "No templates yet"}</h2>
          <p>
            {search
              ? "Try a different search term."
              : "Create reusable messages for your channels when template tools are connected."}
          </p>
        </div>
      </div>
    );
  }

  function resetFilters() {
    setSearch("");
    setChannelFilter("All channels");
    setStatusFilter("Any status");
  }

  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="BROADCAST"
        title="All broadcasts"
        description="Plan and review messages sent to groups of opted-in customers."
        action={
          <button
            className="workspace-button workspace-button--primary"
            onClick={() =>
              onNotify(
                "Broadcast creation is not connected in this prototype. No messages were sent.",
              )
            }
            type="button"
          >
            Create broadcast
          </button>
        }
      />
      <div className="broadcast-controls">
        <label className="workspace-search">
          <Search aria-hidden="true" size={16} />
          <input
            aria-label="Search broadcasts"
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search broadcasts"
            value={search}
          />
        </label>
        <div className="broadcast-controls__filters">
          <Filter aria-hidden="true" size={15} />
          <span>Filters</span>
        </div>
        <label>
          <span>Channel</span>
          <select
            aria-label="Filter broadcasts by channel"
            onChange={(event) => setChannelFilter(event.target.value)}
            value={channelFilter}
          >
            <option>All channels</option>
            {channelList.map((channel) => (
              <option key={channel.id}>{channel.name}</option>
            ))}
          </select>
        </label>
        <label>
          <span>Status</span>
          <select
            aria-label="Filter broadcasts by status"
            onChange={(event) => setStatusFilter(event.target.value)}
            value={statusFilter}
          >
            <option>Any status</option>
            <option>Draft</option>
            <option>Scheduled</option>
            <option>Sent</option>
          </select>
        </label>
        <button
          className="workspace-link-button broadcast-reset"
          onClick={resetFilters}
          type="button"
        >
          <RotateCcw aria-hidden="true" size={14} />
          Clear filters
        </button>
      </div>
      <div className="workspace-table-wrap">
        <table className="workspace-table">
          <thead>
            <tr>
              <th scope="col">Broadcast</th>
              <th scope="col">Channel</th>
              <th scope="col">Status</th>
              <th scope="col">Recipients</th>
              <th scope="col">Scheduled</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td colSpan={5}>
                <div className="table-empty">
                  <span className="empty-panel__icon">
                    <Megaphone aria-hidden="true" size={22} />
                  </span>
                  <h3>
                    {search ||
                    channelFilter !== "All channels" ||
                    statusFilter !== "Any status"
                      ? "No broadcasts match these filters"
                      : "No broadcasts yet"}
                  </h3>
                  <p>
                    Create a broadcast when your channels and opted-in audience
                    are ready.
                  </p>
                  {(search ||
                    channelFilter !== "All channels" ||
                    statusFilter !== "Any status") && (
                    <button
                      className="workspace-link-button"
                      onClick={resetFilters}
                      type="button"
                    >
                      Reset filters
                    </button>
                  )}
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="table-count">Showing 0 broadcasts</p>
    </div>
  );
}

function AnalysisView({ page }: { page: AnalysisPage }) {
  const titles: Record<AnalysisPage, string> = {
    dashboard: "Analysis dashboard",
    reports: "Reports",
    logs: "Logs",
    export: "Export",
  };
  const descriptions: Record<AnalysisPage, string> = {
    dashboard: "Understand how your channels are performing at a glance.",
    reports: "Review and share saved performance reports.",
    logs: "See important events from your communication workspace.",
    export: "Download your workspace data when it becomes available.",
  };

  if (page === "dashboard") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="ANALYSIS"
          title={titles[page]}
          description={descriptions[page]}
          action={<span className="workspace-count-pill">All channels</span>}
        />
        <div className="analytics-cards">
          {[
            ["Messages sent", "Connect a channel to see activity"],
            ["Delivery rate", "Delivery insights will appear here"],
            ["Customer replies", "Reply trends will appear here"],
          ].map(([label, hint]) => (
            <article className="analytics-card" key={label}>
              <span>{label}</span>
              <strong>—</strong>
              <small>{hint}</small>
            </article>
          ))}
        </div>
        <div className="empty-panel">
          <span className="empty-panel__icon">
            <BarChart3 aria-hidden="true" size={23} />
          </span>
          <h2>Your channel activity will show up here</h2>
          <p>
            Once a channel is connected, this page will help you understand
            delivery, conversations, and customer responses.
          </p>
        </div>
      </div>
    );
  }

  const emptyDetails: Record<
    Exclude<AnalysisPage, "dashboard">,
    { icon: LucideIcon; title: string; body: string }
  > = {
    reports: {
      icon: FileText,
      title: "Your reports will be here",
      body: "Connect a channel and create a report when you’re ready to review performance.",
    },
    logs: {
      icon: Search,
      title: "No activity to show yet",
      body: "Important channel and workspace events will appear here.",
    },
    export: {
      icon: Download,
      title: "Your data is not ready to export",
      body: "After your workspace has activity, you’ll be able to download a report here.",
    },
  };
  const empty = emptyDetails[page];
  const EmptyIcon = empty.icon;

  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="ANALYSIS"
        title={titles[page]}
        description={descriptions[page]}
      />
      <div className="empty-panel empty-panel--large">
        <span className="empty-panel__icon">
          <EmptyIcon aria-hidden="true" size={23} />
        </span>
        <h2>{empty.title}</h2>
        <p>{empty.body}</p>
      </div>
    </div>
  );
}

function UtilityView({
  page,
  onNavigate,
  onNotify,
}: {
  page: UtilityPage;
  onNavigate: (view: WorkspaceView) => void;
  onNotify: (message: string) => void;
}) {
  if (page === "guide") {
    return <GuideView onNavigate={onNavigate} />;
  }

  if (page === "developer") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="FOR DEVELOPERS"
          title="Developer tools"
          description="Connect your own systems with secure developer tools."
        />
        <div className="tool-grid">
          <UtilityCard
            icon={Code2}
            title="API keys"
            description="Create and manage keys for your integrations."
            onClick={() =>
              onNotify(
                "API keys will be available when the backend is connected.",
              )
            }
          />
          <UtilityCard
            icon={Network}
            title="Webhooks"
            description="Receive updates when something changes in your workspace."
            onClick={() =>
              onNotify("Webhooks are not connected in this prototype.")
            }
          />
          <UtilityCard
            icon={BookOpen}
            title="API documentation"
            description="Learn how to build with OPV AI Connect."
            onClick={() =>
              onNotify("Developer documentation will be available soon.")
            }
          />
        </div>
        <div className="workspace-info-banner" role="note">
          <ShieldCheck aria-hidden="true" size={19} />
          <p>
            <strong>Keep your account safe</strong>
            <span>
              Do not share API keys. Developer credentials are not generated by
              this preview.
            </span>
          </p>
        </div>
      </div>
    );
  }

  if (page === "people") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="YOUR TEAM AND CONTACTS"
          title="People"
          description="Keep your teammates and customer contacts organized."
          action={
            <button
              className="workspace-button workspace-button--primary"
              onClick={() =>
                onNotify(
                  "Inviting teammates is not connected in this prototype.",
                )
              }
              type="button"
            >
              <Users aria-hidden="true" size={16} /> Invite a teammate
            </button>
          }
        />
        <div className="people-overview">
          <UtilityCard
            icon={Users}
            title="Team members"
            description="There are no teammates in this sample workspace yet."
            action="Invite people"
            onClick={() =>
              onNotify("Inviting teammates is not connected in this prototype.")
            }
          />
          <UtilityCard
            icon={FileText}
            title="Customer contacts"
            description="Import a contact list when your messaging channels are ready."
            action="Import contacts"
            onClick={() =>
              onNotify(
                "Contact imports will be available when the backend is connected.",
              )
            }
          />
        </div>
        <div className="empty-panel empty-panel--compact">
          <span className="empty-panel__icon">
            <Users aria-hidden="true" size={22} />
          </span>
          <h2>Your people will appear here</h2>
          <p>Contacts and teammates are not connected in this preview.</p>
        </div>
      </div>
    );
  }

  if (page === "content") {
    return (
      <div className="workspace-page">
        <PageIntro
          eyebrow="MESSAGES AND MATERIALS"
          title="Content"
          description="Keep the messages and templates your team uses in one place."
          action={
            <button
              className="workspace-button workspace-button--primary"
              onClick={() =>
                onNotify("Creating content is not connected in this prototype.")
              }
              type="button"
            >
              <FileText aria-hidden="true" size={16} /> Create content
            </button>
          }
        />
        <div className="tool-grid">
          <UtilityCard
            icon={Mail}
            title="Message templates"
            description="Reusable messages for common customer conversations."
            onClick={() =>
              onNotify(
                "Templates will be available when the backend is connected.",
              )
            }
          />
          <UtilityCard
            icon={MessageCircle}
            title="Saved replies"
            description="Quick answers to help your team respond consistently."
            onClick={() =>
              onNotify("Saved replies are not connected in this prototype.")
            }
          />
          <UtilityCard
            icon={BookOpen}
            title="Knowledge for AI agents"
            description="Helpful, approved information for your AI assistants."
            onClick={() =>
              onNotify(
                "Agent knowledge tools are not connected in this prototype.",
              )
            }
          />
        </div>
        <div className="empty-panel empty-panel--compact">
          <span className="empty-panel__icon">
            <FileText aria-hidden="true" size={22} />
          </span>
          <h2>No content added yet</h2>
          <p>Your saved messages and templates will be listed here.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="PLANS"
        title="Pricing"
        description="Choose a plan that fits the way your team communicates."
      />
      <div className="pricing-preview">
        <span className="pricing-preview__icon">
          <CreditCard aria-hidden="true" size={22} />
        </span>
        <h2>Plan details are coming soon</h2>
        <p>
          Plans and usage pricing will appear here when billing is connected. No
          charges can be made from this preview.
        </p>
        <button
          className="workspace-button workspace-button--secondary"
          onClick={() => onNavigate({ kind: "overview" })}
          type="button"
        >
          Back to workspace
        </button>
      </div>
    </div>
  );
}

function UtilityCard({
  icon: Icon,
  title,
  description,
  action = "Learn more",
  onClick,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: string;
  onClick: () => void;
}) {
  return (
    <button className="utility-card" onClick={onClick} type="button">
      <span className="utility-card__icon">
        <Icon aria-hidden="true" size={20} />
      </span>
      <strong>{title}</strong>
      <span className="utility-card__description">{description}</span>
      <span className="workspace-link-button">
        {action} <ArrowRight aria-hidden="true" size={14} />
      </span>
    </button>
  );
}

export function PrototypeDashboard() {
  const dispatch = useAppDispatch();
  const user = useAppSelector((state) => state.auth.user);
  const authError = useAppSelector((state) => state.auth.error);
  const [view, setView] = useState<WorkspaceView>({ kind: "overview" });
  const [channelsExpanded, setChannelsExpanded] = useState(true);
  const [broadcastExpanded, setBroadcastExpanded] = useState(true);
  const [analysisExpanded, setAnalysisExpanded] = useState(true);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedUseCase, setSelectedUseCase] = useState("support");
  const [startedChannels, setStartedChannels] = useState<ChannelId[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  function navigate(nextView: WorkspaceView) {
    setView(nextView);
    setMobileMenuOpen(false);
    setNotice(null);
  }

  function openChannel(id: ChannelId) {
    setSelectedUseCase(channelById[id].useCases[0]?.id ?? "support");
    navigate({ kind: "channel", id, stage: "purpose" });
  }

  function startChannelSetup(id: ChannelId) {
    setStartedChannels((current) =>
      current.includes(id) ? current : [...current, id],
    );
    setView({ kind: "channels" });
    setMobileMenuOpen(false);
    setNotice(
      `${channelById[id].name} setup guide added. No provider has been connected.`,
    );
  }

  function notify(message: string) {
    setNotice(message);
  }

  if (!user || user.onboardingStatus !== "completed") {
    const onboardingPending =
      user !== null && user.onboardingStatus !== "completed";

    return (
      <main className="dashboard-locked">
        <div className="dashboard-locked__card">
          <span className="dashboard-locked__icon">
            <ShieldCheck aria-hidden="true" size={25} />
          </span>
          <p className="workspace-eyebrow">WORKSPACE ACCESS</p>
          <h1>
            {onboardingPending
              ? "Workspace setup is pending"
              : "Sign in to open your workspace"}
          </h1>
          <p>
            {onboardingPending
              ? "Your account is verified, but dashboard access is available only after your organization completes onboarding."
              : "Sign in to your account to access your workspace."}
          </p>
          {authError && (
            <p className="auth-error" role="alert">
              {authError}
            </p>
          )}
          {!onboardingPending && (
            <Link
              className="workspace-button workspace-button--primary"
              href="/login"
            >
              Go to login
            </Link>
          )}
        </div>
      </main>
    );
  }

  const viewTitle =
    view.kind === "overview"
      ? "Overview"
      : view.kind === "channels"
        ? "Channels"
        : view.kind === "channel"
          ? channelById[view.id].name
          : view.kind === "numbers"
            ? {
                numbers: "Numbers",
                requests: "My requests",
                compliance: "Tools and Compliance",
              }[view.page]
            : view.kind === "broadcast"
              ? view.page === "broadcasts"
                ? "Broadcasts"
                : "Templates"
              : view.kind === "analysis"
                ? `Analysis / ${analysisItems.find((item) => item.id === view.page)?.label ?? "Dashboard"}`
                : view.kind === "account"
                  ? "Account & Security"
                  : utilityTitles[view.page];

  return (
    <main className="workspace-app">
      {mobileMenuOpen && (
        <button
          aria-label="Close navigation"
          className="workspace-sidebar-backdrop"
          onClick={() => setMobileMenuOpen(false)}
          type="button"
        />
      )}

      <aside
        aria-label="Workspace sidebar"
        className={`workspace-sidebar${mobileMenuOpen ? " is-open" : ""}`}
      >
        <div className="workspace-sidebar__brand-row">
          <Link
            aria-label="OPV AI Connect home"
            className="workspace-brand"
            href="/"
          >
            <span className="workspace-brand__mark">
              <Network aria-hidden="true" size={19} />
            </span>
            <span>
              <strong>OPV AI</strong>
              <small>CONNECT</small>
            </span>
          </Link>
          <button
            aria-label="Close navigation"
            className="workspace-mobile-close"
            onClick={() => setMobileMenuOpen(false)}
            type="button"
          >
            <X aria-hidden="true" size={18} />
          </button>
        </div>

        <nav aria-label="Workspace navigation" className="workspace-nav">
          <p className="workspace-nav__label">WORKSPACE</p>
          <NavigationButton
            active={view.kind === "overview"}
            onClick={() => navigate({ kind: "overview" })}
          >
            <LayoutDashboard aria-hidden="true" size={17} />
            <span>Overview</span>
          </NavigationButton>

          <button
            aria-expanded={channelsExpanded}
            className="workspace-nav__group"
            onClick={() => setChannelsExpanded((expanded) => !expanded)}
            type="button"
          >
            <MessageCircle aria-hidden="true" size={17} />
            <span>Channels and Numbers</span>
            <ChevronDown
              aria-hidden="true"
              className={channelsExpanded ? "" : "is-collapsed"}
              size={15}
            />
          </button>
          {channelsExpanded && (
            <div className="workspace-nav__children">
              <NavigationButton
                active={view.kind === "channels" || view.kind === "channel"}
                onClick={() => navigate({ kind: "channels" })}
              >
                <span>Channels</span>
              </NavigationButton>
              <NavigationButton
                active={view.kind === "numbers" && view.page === "numbers"}
                onClick={() => navigate({ kind: "numbers", page: "numbers" })}
              >
                <span>Numbers</span>
              </NavigationButton>
              <NavigationButton
                active={view.kind === "numbers" && view.page === "compliance"}
                onClick={() =>
                  navigate({ kind: "numbers", page: "compliance" })
                }
              >
                <span>Tools and Compliance</span>
              </NavigationButton>
              <NavigationButton
                active={view.kind === "numbers" && view.page === "requests"}
                onClick={() => navigate({ kind: "numbers", page: "requests" })}
              >
                <span>My requests</span>
              </NavigationButton>
            </div>
          )}

          <button
            aria-expanded={broadcastExpanded}
            className="workspace-nav__group"
            onClick={() => setBroadcastExpanded((expanded) => !expanded)}
            type="button"
          >
            <Megaphone aria-hidden="true" size={17} />
            <span>Broadcast</span>
            <ChevronDown
              aria-hidden="true"
              className={broadcastExpanded ? "" : "is-collapsed"}
              size={15}
            />
          </button>
          {broadcastExpanded && (
            <div className="workspace-nav__children">
              <NavigationButton
                active={view.kind === "broadcast" && view.page === "broadcasts"}
                onClick={() =>
                  navigate({ kind: "broadcast", page: "broadcasts" })
                }
              >
                <span>Broadcasts</span>
              </NavigationButton>
              <NavigationButton
                active={view.kind === "broadcast" && view.page === "templates"}
                onClick={() =>
                  navigate({ kind: "broadcast", page: "templates" })
                }
              >
                <span>Templates</span>
              </NavigationButton>
            </div>
          )}

          <button
            aria-expanded={analysisExpanded}
            className="workspace-nav__group"
            onClick={() => setAnalysisExpanded((expanded) => !expanded)}
            type="button"
          >
            <BarChart3 aria-hidden="true" size={17} />
            <span>Analysis</span>
            <ChevronDown
              aria-hidden="true"
              className={analysisExpanded ? "" : "is-collapsed"}
              size={15}
            />
          </button>
          {analysisExpanded && (
            <div className="workspace-nav__children">
              {analysisItems.map((item) => (
                <NavigationButton
                  active={view.kind === "analysis" && view.page === item.id}
                  key={item.id}
                  onClick={() => navigate({ kind: "analysis", page: item.id })}
                >
                  <span>{item.label}</span>
                </NavigationButton>
              ))}
            </div>
          )}

          <p className="workspace-nav__label workspace-nav__label--spaced">
            TOOLS
          </p>
          <NavigationButton
            active={view.kind === "utility" && view.page === "guide"}
            onClick={() => navigate({ kind: "utility", page: "guide" })}
          >
            <BookOpen aria-hidden="true" size={17} />
            <span>Guide</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "utility" && view.page === "developer"}
            onClick={() => navigate({ kind: "utility", page: "developer" })}
          >
            <Code2 aria-hidden="true" size={17} />
            <span>Developer tools</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "utility" && view.page === "people"}
            onClick={() => navigate({ kind: "utility", page: "people" })}
          >
            <Users aria-hidden="true" size={17} />
            <span>People</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "utility" && view.page === "content"}
            onClick={() => navigate({ kind: "utility", page: "content" })}
          >
            <FileText aria-hidden="true" size={17} />
            <span>Content</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "account"}
            onClick={() => navigate({ kind: "account" })}
          >
            <ShieldCheck aria-hidden="true" size={17} />
            <span>Account &amp; Security</span>
          </NavigationButton>
        </nav>

        <div className="workspace-sidebar__bottom">
          <div className="workspace-mode-card">
            <span>
              <ShieldCheck aria-hidden="true" size={17} />
            </span>
            <div>
              <strong>Preview workspace</strong>
              <small>No live services connected</small>
            </div>
          </div>
          <div className="workspace-profile">
            <span aria-hidden="true" className="workspace-profile__avatar">
              {user.displayName.slice(0, 1).toUpperCase()}
            </span>
            <span className="workspace-profile__details">
              <strong>{user.displayName}</strong>
              <small>{user.email}</small>
            </span>
            <button
              aria-label="Sign out"
              className="workspace-signout"
              onClick={async () => {
                const result = await dispatch(signOut());
                if (signOut.rejected.match(result)) {
                  notify(result.payload ?? "Could not sign out securely.");
                }
              }}
              type="button"
            >
              <LogOut aria-hidden="true" size={17} />
            </button>
          </div>
        </div>
      </aside>

      <section className="workspace-main">
        <header className="workspace-topbar">
          <div className="workspace-topbar__left">
            <button
              aria-label="Open navigation"
              className="workspace-menu-button"
              onClick={() => setMobileMenuOpen(true)}
              type="button"
            >
              <Menu aria-hidden="true" size={20} />
            </button>
            <div aria-label="Breadcrumb" className="workspace-breadcrumb">
              <span>Workspace</span>
              <ChevronRight aria-hidden="true" size={14} />
              <strong>{viewTitle}</strong>
            </div>
          </div>
          <div className="workspace-topbar__actions">
            <span className="workspace-topbar__preview">
              <span />
              Preview mode
            </span>
            <button
              className="workspace-help-button"
              onClick={() => navigate({ kind: "utility", page: "guide" })}
              type="button"
            >
              <CircleHelp aria-hidden="true" size={17} />
              Help
            </button>
          </div>
        </header>

        <div className="workspace-content">
          {notice && (
            <div className="workspace-notice" role="status">
              <ShieldCheck aria-hidden="true" size={17} />
              <span>{notice}</span>
              <button
                aria-label="Dismiss message"
                onClick={() => setNotice(null)}
                type="button"
              >
                <X aria-hidden="true" size={16} />
              </button>
            </div>
          )}

          {view.kind === "overview" && (
            <OverviewView
              onNavigate={navigate}
              onOpenChannel={openChannel}
              setupCount={startedChannels.length}
            />
          )}
          {view.kind === "channels" && (
            <ChannelsView
              onOpenChannel={openChannel}
              startedChannels={startedChannels}
            />
          )}
          {view.kind === "channel" && (
            <ChannelSetupView
              channel={channelById[view.id]}
              onBack={() =>
                view.stage === "setup"
                  ? setView({ ...view, stage: "purpose" })
                  : navigate({ kind: "channels" })
              }
              onNext={() => setView({ ...view, stage: "setup" })}
              onSelectUseCase={setSelectedUseCase}
              onStartSetup={() => startChannelSetup(view.id)}
              selectedUseCase={selectedUseCase}
              stage={view.stage}
              started={startedChannels.includes(view.id)}
            />
          )}
          {view.kind === "numbers" && view.page === "compliance" && (
            <ToolsComplianceView onNotify={notify} />
          )}
          {view.kind === "numbers" &&
            (view.page === "numbers" || view.page === "requests") && (
              <NumbersView
                onNavigate={navigate}
                onNotify={notify}
                page={view.page}
              />
            )}
          {view.kind === "broadcast" && (
            <BroadcastView onNotify={notify} page={view.page} />
          )}
          {view.kind === "analysis" && <AnalysisView page={view.page} />}
          {view.kind === "utility" && (
            <UtilityView
              onNavigate={navigate}
              onNotify={notify}
              page={view.page}
            />
          )}
          {view.kind === "account" && (
            <AccountSecurityPanel onNotify={notify} />
          )}
        </div>
      </section>
    </main>
  );
}
