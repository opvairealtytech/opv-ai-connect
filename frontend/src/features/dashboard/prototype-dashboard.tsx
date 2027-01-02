"use client";

import { Fragment, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Bot,
  Check,
  ChevronRight,
  CircleHelp,
  Code2,
  CreditCard,
  FileText,
  LayoutDashboard,
  LogOut,
  Mail,
  Menu,
  Megaphone,
  MessageCircle,
  Network,
  PhoneCall,
  Search,
  ShieldCheck,
  Smartphone,
  Users,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import { signOut } from "@/lib/redux/auth-slice";
import { AccountSecurityPanel } from "@/features/auth/account-security-panel";
import { AgentWorkspace } from "@/features/agents/agent-workspace";
import { ChannelProductWorkspace } from "@/features/communication/channel-product-workspace";
import {
  communicationApi,
  type ChannelProductType,
  type WorkspaceReadiness,
} from "@/features/communication/communication-api";
import { KnowledgeWorkspace } from "@/features/knowledge/knowledge-workspace";
import { PeopleWorkspace } from "@/features/people/people-workspace";
import type { AuthUser } from "@/features/auth/auth-api";
import { useWorkspaces } from "@/features/workspaces/use-workspaces";
import { WorkspaceSwitcher, WorkspacesPage } from "@/features/workspaces/workspace-controls";
import "./dashboard.css";

type ChannelId = "sms" | "whatsapp" | "email" | "telephone";
type NumberPage = "numbers" | "requests" | "compliance";
type UtilityPage = "guide" | "developer" | "content" | "pricing";
type UnavailableFeature =
  | "conversations"
  | "automations"
  | "campaigns"
  | "templates"
  | "reports";
type WorkspaceView =
  | { kind: "overview" }
  | { kind: "product"; product: ChannelProductType }
  | { kind: "ai_employees" }
  | { kind: "customers" }
  | { kind: "knowledge" }
  | { kind: "channels" }
  | { kind: "channel"; id: ChannelId; stage: "purpose" | "setup" }
  | { kind: "numbers"; page: NumberPage }
  | { kind: "team" }
  | { kind: "feature_unavailable"; feature: UnavailableFeature }
  | { kind: "utility"; page: UtilityPage }
  | { kind: "account" }
  | { kind: "workspaces" };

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
  telephone: channelList[3],
};

const unavailableFeatureDetails: Record<
  UnavailableFeature,
  { eyebrow: string; title: string; description: string; detail: string }
> = {
  conversations: {
    eyebrow: "CONVERSATIONS",
    title: "Conversations",
    description: "View and manage customer enquiries across phone, WhatsApp, SMS, email, and website chat.",
    detail: "Live conversation routing and inbox history are not connected yet. No simulated conversations are shown.",
  },
  automations: {
    eyebrow: "AUTOMATIONS",
    title: "Automations",
    description: "Coordinate follow-ups, appointment workflows, and team handovers.",
    detail: "Workflow automation rules are not connected yet. Configure your AI Employees and Customers first.",
  },
  campaigns: {
    eyebrow: "CAMPAIGNS",
    title: "Campaigns",
    description: "Run omnichannel WhatsApp, SMS, and email campaigns independently of AI employees.",
    detail: "Campaign delivery and consent-verified outreach are not connected yet.",
  },
  templates: {
    eyebrow: "TEMPLATES",
    title: "Templates",
    description: "Manage approved WhatsApp, SMS, and email message templates.",
    detail: "Template authoring and provider approval sync are not connected yet.",
  },
  reports: {
    eyebrow: "REPORTS",
    title: "Reports",
    description: "Review real conversation volume, response outcomes, and team activity.",
    detail: "Reporting will populate automatically once live channels and AI runtimes are connected.",
  },
};

const utilityTitles: Record<UtilityPage, string> = {
  guide: "Guide",
  developer: "Developer APIs",
  content: "Content",
  pricing: "Billing & Usage",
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
  workspaceId,
  token,
  onNavigate,
}: {
  workspaceId: string;
  token: string | null;
  onNavigate: (view: WorkspaceView) => void;
}) {
  const [readiness, setReadiness] = useState<WorkspaceReadiness | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    communicationApi
      .readiness(token, workspaceId)
      .then((res) => {
        if (active) setReadiness(res);
      })
      .catch(() => {
        // Keep overview resilient when offline in unit tests
      });
    return () => {
      active = false;
    };
  }, [token, workspaceId]);

  const productLabels: Record<ChannelProductType, { name: string; action: string }> = {
    whatsapp: { name: "WhatsApp", action: "Send WhatsApp message" },
    sms: { name: "SMS", action: "Send SMS" },
    email: { name: "Email", action: "Send email" },
    telephony: { name: "Cloud Telephony", action: "Manage business calls" },
  };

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
          <p className="workspace-eyebrow">OMNICHANNEL PLATFORM</p>
          <h2 id="getting-started-heading">
            Communication products &amp; AI employees
          </h2>
          <p>
            Use WhatsApp, SMS, Email, and Cloud Telephony independently, or pair
            them with AI Employees and shared Customer data.
          </p>
          <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap" }}>
            <button
              className="workspace-button workspace-button--primary"
              onClick={() => onNavigate({ kind: "product", product: "whatsapp" })}
              type="button"
            >
              Send WhatsApp message <ArrowRight aria-hidden="true" size={16} />
            </button>
            <button
              className="workspace-button workspace-button--secondary"
              onClick={() => onNavigate({ kind: "ai_employees" })}
              type="button"
            >
              Create AI employee
            </button>
          </div>
        </div>
        <div
          className="welcome-panel__progress"
          aria-label="Service connection readiness"
          role="group"
        >
          <div className="welcome-panel__progress-ring">
            <strong>0</strong>
            <span>of 4</span>
          </div>
          <p>live channels connected</p>
          <small>
            {readiness
              ? `${readiness.customers_count} customers · ${readiness.ai_employees_count} AI employees · ${readiness.knowledge_sources_count} knowledge sources`
              : "Authentication OTPs remain isolated from customer messaging."}
          </small>
        </div>
      </section>

      <section aria-label="Workspace shortcuts" className="workspace-shortcuts">
        <div className="workspace-section-heading">
          <div>
            <p className="workspace-eyebrow">DIRECT ENTRY POINTS</p>
            <h2>Start with any product</h2>
          </div>
        </div>
        <div className="shortcut-grid">
          <ShortcutCard
            color="green"
            description="Configure WhatsApp Business numbers and messaging."
            icon={MessageCircle}
            label="Send WhatsApp message"
            onClick={() => onNavigate({ kind: "product", product: "whatsapp" })}
            action="Open WhatsApp"
          />
          <ShortcutCard
            color="coral"
            description="Manage SMS sender IDs for OTP, transactional, or API traffic."
            icon={Smartphone}
            label="Send SMS"
            onClick={() => onNavigate({ kind: "product", product: "sms" })}
            action="Open SMS"
          />
          <ShortcutCard
            color="blue"
            description="Configure sending domains and email communications."
            icon={Mail}
            label="Send email"
            onClick={() => onNavigate({ kind: "product", product: "email" })}
            action="Open Email"
          />
          <ShortcutCard
            color="amber"
            description="Manage business phone numbers and calling workflows."
            icon={PhoneCall}
            label="Manage business calls"
            onClick={() => onNavigate({ kind: "product", product: "telephony" })}
            action="Open Cloud Telephony"
          />
          <ShortcutCard
            color="violet"
            description="Build and configure AI assistants using shared channels."
            icon={Bot}
            label="Create AI employee"
            onClick={() => onNavigate({ kind: "ai_employees" })}
            action="Open AI Employees"
          />
          <ShortcutCard
            color="pink"
            description="Manage centralized customer contacts and leads."
            icon={Users}
            label="Add customers"
            onClick={() => onNavigate({ kind: "customers" })}
            action="Open Customers"
          />
          <ShortcutCard
            color="peach"
            description="Plan omnichannel broadcasts (provider setup required)."
            icon={Megaphone}
            label="Create campaign"
            onClick={() =>
              onNavigate({ kind: "feature_unavailable", feature: "campaigns" })
            }
            action="Open Campaigns"
          />
        </div>
      </section>

      <section
        aria-labelledby="your-channels-heading"
        className="workspace-section"
      >
        <div className="workspace-section-heading">
          <div>
            <p className="workspace-eyebrow">SERVICE READINESS &amp; ACTIVITY</p>
            <h2 id="your-channels-heading">Platform status</h2>
          </div>
        </div>
        <div className="channel-quick-grid">
          {(["whatsapp", "sms", "email", "telephony"] as ChannelProductType[]).map(
            (ctype) => {
              const item = readiness?.products.find(
                (p) => p.channel_type === ctype,
              );
              return (
                <button
                  key={ctype}
                  type="button"
                  className="shortcut-card"
                  onClick={() => onNavigate({ kind: "product", product: ctype })}
                >
                  <span className="shortcut-card__body">
                    <strong>{productLabels[ctype].name}</strong>
                    <small>
                      {item
                        ? item.status_label
                        : "Setup required (no live provider connected)"}
                    </small>
                    <span className="shortcut-card__action">
                      {productLabels[ctype].action}{" "}
                      <ArrowRight aria-hidden="true" size={14} />
                    </span>
                  </span>
                </button>
              );
            },
          )}
        </div>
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
            Manage AI agent configurations or browse setup guides for the other
            channels. Live conversations and channel delivery are not connected.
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
    action: "Open Campaigns",
    view: {
      kind: "feature_unavailable",
      feature: "campaigns",
    } satisfies WorkspaceView,
  },
  {
    title: "Plan your first campaign",
    description:
      "Choose an audience and send useful updates to people who opted in.",
    details:
      "Always collect customer permission and follow the messaging policies for your region.",
    action: "View Campaigns",
    view: {
      kind: "feature_unavailable",
      feature: "campaigns",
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

function UnavailableFeatureView({
  feature,
  onBack,
}: {
  feature: UnavailableFeature;
  onBack: () => void;
}) {
  const info = unavailableFeatureDetails[feature];
  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow={info.eyebrow}
        title={info.title}
        description={info.description}
      />
      <div className="empty-panel">
        <span className="empty-panel__icon">
          <ShieldCheck aria-hidden="true" size={24} />
        </span>
        <h2>Not yet connected</h2>
        <p>{info.detail}</p>
        <button
          className="workspace-button workspace-button--secondary"
          onClick={onBack}
          type="button"
        >
          Back to Overview
        </button>
      </div>
    </div>
  );
}

function TeamPermissionsView({
  workspaceName,
  role,
  onManageWorkspaces,
}: {
  workspaceName: string;
  role: string;
  onManageWorkspaces: () => void;
}) {
  return (
    <div className="workspace-page">
      <PageIntro
        eyebrow="SETTINGS"
        title="Team & Permissions"
        description={`Manage access and roles for ${workspaceName}.`}
        action={
          <button
            className="workspace-button workspace-button--secondary"
            onClick={onManageWorkspaces}
            type="button"
          >
            Manage workspaces
          </button>
        }
      />
      <div className="empty-panel">
        <span className="empty-panel__icon">
          <Users aria-hidden="true" size={24} />
        </span>
        <h2>Your current role: {role}</h2>
        <p>
          Owners and administrators can create AI Employees and manage Customers.
          Team invitations and custom role management are not connected yet.
        </p>
      </div>
    </div>
  );
}

export function PrototypeDashboard() {
  const user = useAppSelector((state) => state.auth.user);
  const authError = useAppSelector((state) => state.auth.error);
  const token = useAppSelector((state) => state.auth.accessToken);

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

  return <DashboardShell key={user.id} user={user} token={token} />;
}

function DashboardShell({ user, token }: { user: AuthUser; token: string | null }) {
  const dispatch = useAppDispatch();
  const manager = useWorkspaces(token);
  const [agentDirty, setAgentDirty] = useState(false);
  const [agentBusy, setAgentBusy] = useState(false);
  const [view, setView] = useState<WorkspaceView>({ kind: "overview" });
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedUseCase, setSelectedUseCase] = useState("support");
  const [previewChannels, setPreviewChannels] = useState<{
    workspaceId: string | null;
    channels: ChannelId[];
  }>({ workspaceId: null, channels: [] });
  const startedChannels = previewChannels.workspaceId === manager.workspace?.id
    ? previewChannels.channels : [];
  const [notice, setNotice] = useState<string | null>(null);

  function canLeaveAgent() {
    if (agentBusy) return false;
    return !agentDirty || window.confirm(view.kind === "customers" ? "Discard unsaved customer changes?" : "Discard unsaved AI employee changes?");
  }

  function navigate(nextView: WorkspaceView) {
    if (manager.busy || !canLeaveAgent()) return;
    setAgentDirty(false);
    setView(nextView);
    setMobileMenuOpen(false);
    setNotice(null);
  }

  function switchWorkspace(id: string) {
    if (id === manager.workspace?.id || manager.busy || !canLeaveAgent()) return;
    if (!manager.select(id)) return;
    setAgentDirty(false);
    setPreviewChannels({ workspaceId: id, channels: [] });
    setSelectedUseCase("support");
    setNotice(null);
    setMobileMenuOpen(false);
    if (view.kind === "workspaces") setView({ kind: "overview" });
  }

  function workspaceCreated() {
    setPreviewChannels({ workspaceId: null, channels: [] });
    setSelectedUseCase("support");
    setAgentDirty(false);
    setView({ kind: "overview" });
    setNotice("Workspace created.");
  }

  function openChannel(id: ChannelId) {
    setSelectedUseCase(channelById[id].useCases[0]?.id ?? "support");
    navigate({ kind: "channel", id, stage: "purpose" });
  }

  function startChannelSetup(id: ChannelId) {
    if (!manager.workspace) return;
    setPreviewChannels({
      workspaceId: manager.workspace.id,
      channels: startedChannels.includes(id) ? startedChannels : [...startedChannels, id],
    });
    setView({ kind: "channels" });
    setMobileMenuOpen(false);
    setNotice(
      `${channelById[id].name} setup guide added. No provider has been connected.`,
    );
  }

  function notify(message: string) {
    setNotice(message);
  }

  const workspace = manager.workspace;
  const workspacePage = view.kind === "workspaces" || (!workspace && view.kind !== "account");
  const peopleOpen = !workspacePage && view.kind === "customers";
  const agentStudioOpen = !workspacePage && view.kind === "ai_employees";

  const viewTitle =
    (view.kind === "workspaces" || workspacePage) ? "Workspaces" : view.kind === "overview"
      ? "Overview"
      : view.kind === "product"
        ? {
            whatsapp: "WhatsApp",
            sms: "SMS",
            email: "Email",
            telephony: "Cloud Telephony",
          }[view.product]
        : view.kind === "ai_employees"
          ? "AI Employees"
          : view.kind === "customers"
            ? "Customers"
            : view.kind === "knowledge"
              ? "Knowledge Base"
              : view.kind === "channels"
                ? "Channels"
                : view.kind === "channel"
                  ? channelById[view.id].name
                  : view.kind === "numbers"
                    ? "Phone Numbers"
                    : view.kind === "team"
                      ? "Team & Permissions"
                      : view.kind === "feature_unavailable"
                        ? unavailableFeatureDetails[view.feature].title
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

        <WorkspaceSwitcher
          manager={manager}
          tokenAvailable={!!token}
          disabled={agentBusy}
          onSelect={switchWorkspace}
          onManage={() => navigate({ kind: "workspaces" })}
        />

        <nav aria-label="Workspace navigation" className="workspace-nav">
          <NavigationButton
            active={view.kind === "overview"}
            onClick={() => navigate({ kind: "overview" })}
          >
            <LayoutDashboard aria-hidden="true" size={17} />
            <span>Overview</span>
          </NavigationButton>

          <p className="workspace-nav__label workspace-nav__label--spaced">
            COMMUNICATION
          </p>
          <NavigationButton
            active={view.kind === "product" && view.product === "whatsapp"}
            onClick={() => navigate({ kind: "product", product: "whatsapp" })}
          >
            <MessageCircle aria-hidden="true" size={17} />
            <span>WhatsApp</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "product" && view.product === "sms"}
            onClick={() => navigate({ kind: "product", product: "sms" })}
          >
            <Smartphone aria-hidden="true" size={17} />
            <span>SMS</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "product" && view.product === "email"}
            onClick={() => navigate({ kind: "product", product: "email" })}
          >
            <Mail aria-hidden="true" size={17} />
            <span>Email</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "product" && view.product === "telephony"}
            onClick={() => navigate({ kind: "product", product: "telephony" })}
          >
            <PhoneCall aria-hidden="true" size={17} />
            <span>Cloud Telephony</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "feature_unavailable" && view.feature === "conversations"}
            onClick={() => navigate({ kind: "feature_unavailable", feature: "conversations" })}
          >
            <MessageCircle aria-hidden="true" size={17} />
            <span>Conversations</span>
          </NavigationButton>

          <p className="workspace-nav__label workspace-nav__label--spaced">
            AI &amp; AUTOMATION
          </p>
          <NavigationButton
            active={view.kind === "ai_employees"}
            onClick={() => navigate({ kind: "ai_employees" })}
          >
            <Bot aria-hidden="true" size={17} />
            <span>AI Employees</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "feature_unavailable" && view.feature === "automations"}
            onClick={() => navigate({ kind: "feature_unavailable", feature: "automations" })}
          >
            <Workflow aria-hidden="true" size={17} />
            <span>Automations</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "knowledge"}
            onClick={() => navigate({ kind: "knowledge" })}
          >
            <BookOpen aria-hidden="true" size={17} />
            <span>Knowledge Base</span>
          </NavigationButton>

          <p className="workspace-nav__label workspace-nav__label--spaced">
            BUSINESS MANAGEMENT
          </p>
          <NavigationButton
            active={view.kind === "customers"}
            onClick={() => navigate({ kind: "customers" })}
          >
            <Users aria-hidden="true" size={17} />
            <span>Customers</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "feature_unavailable" && view.feature === "campaigns"}
            onClick={() => navigate({ kind: "feature_unavailable", feature: "campaigns" })}
          >
            <Megaphone aria-hidden="true" size={17} />
            <span>Campaigns</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "feature_unavailable" && view.feature === "templates"}
            onClick={() => navigate({ kind: "feature_unavailable", feature: "templates" })}
          >
            <FileText aria-hidden="true" size={17} />
            <span>Templates</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "feature_unavailable" && view.feature === "reports"}
            onClick={() => navigate({ kind: "feature_unavailable", feature: "reports" })}
          >
            <BarChart3 aria-hidden="true" size={17} />
            <span>Reports</span>
          </NavigationButton>

          <p className="workspace-nav__label workspace-nav__label--spaced">
            ADMINISTRATION
          </p>
          <NavigationButton
            active={view.kind === "team"}
            onClick={() => navigate({ kind: "team" })}
          >
            <Users aria-hidden="true" size={17} />
            <span>Team &amp; Permissions</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "utility" && view.page === "developer"}
            onClick={() => navigate({ kind: "utility", page: "developer" })}
          >
            <Code2 aria-hidden="true" size={17} />
            <span>Developer APIs</span>
          </NavigationButton>
          <NavigationButton
            active={view.kind === "utility" && view.page === "pricing"}
            onClick={() => navigate({ kind: "utility", page: "pricing" })}
          >
            <CreditCard aria-hidden="true" size={17} />
            <span>Billing &amp; Usage</span>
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
              <strong>{agentStudioOpen ? "Configuration management" : peopleOpen ? "Customer management" : "Service previews"}</strong>
              <small>{agentStudioOpen ? "AI runtime not connected" : "Live channels not connected"}</small>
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
                if (!canLeaveAgent()) return;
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
              <span>{workspace?.name ?? "Workspace"}</span>
              <ChevronRight aria-hidden="true" size={14} />
              <strong>{viewTitle}</strong>
            </div>
          </div>
          <div className="workspace-topbar__actions">
            <span className="workspace-topbar__preview">
              <span />
              {agentStudioOpen ? "AI Employees" : peopleOpen ? "Customers" : "Workspace"}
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

          {workspacePage ? (
            <WorkspacesPage
              manager={manager}
              tokenAvailable={!!token}
              disabled={agentBusy}
              onSelect={switchWorkspace}
              onCreated={workspaceCreated}
            />
          ) : (
            <Fragment key={workspace?.id ?? "account"}>
              {view.kind === "overview" && workspace && (
                <OverviewView
                  workspaceId={workspace.id}
                  token={token}
                  onNavigate={navigate}
                />
              )}
              {view.kind === "product" && workspace && token && (
                <ChannelProductWorkspace
                  product={view.product}
                  workspace={workspace}
                  token={token}
                />
              )}
              {view.kind === "channels" && (
                <ChannelsView
                  onOpenChannel={openChannel}
                  startedChannels={startedChannels}
                />
              )}
              {view.kind === "ai_employees" && workspace && token && (
                <AgentWorkspace
                  workspace={workspace}
                  token={token}
                  parentBusy={manager.busy}
                  onDirty={setAgentDirty}
                  onBusy={setAgentBusy}
                />
              )}
              {view.kind === "knowledge" && workspace && token && (
                <KnowledgeWorkspace workspace={workspace} token={token} />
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
              {view.kind === "team" && workspace && (
                <TeamPermissionsView
                  workspaceName={workspace.name}
                  role={workspace.role}
                  onManageWorkspaces={() => navigate({ kind: "workspaces" })}
                />
              )}
              {view.kind === "feature_unavailable" && (
                <UnavailableFeatureView
                  feature={view.feature}
                  onBack={() => navigate({ kind: "overview" })}
                />
              )}
              {peopleOpen && workspace && token && (
                <PeopleWorkspace workspace={workspace} token={token} parentBusy={manager.busy} onDirty={setAgentDirty} onBusy={setAgentBusy} />
              )}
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
            </Fragment>
          )}
        </div>
      </section>
    </main>
  );
}
