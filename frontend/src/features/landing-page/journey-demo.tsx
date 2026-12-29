"use client";

import {
  Building2,
  Check,
  GraduationCap,
  HeartPulse,
  Mail,
  MessageCircle,
  Phone,
  Play,
  RotateCcw,
  Sparkles,
  Truck,
} from "lucide-react";
import { useState } from "react";

const journeys = [
  {
    name: "Real Estate",
    icon: Building2,
    heading: "Real Estate customer journey",
    description: "Convert every enquiry into an informed next step.",
    steps: [
      ["New property lead", "Lead from a WhatsApp inquiry", MessageCircle],
      ["Qualify with AI", "Collect budget and location", Sparkles],
      ["Send property details", "WhatsApp property information", MessageCircle],
      ["Follow up by voice", "Offer appointment options", Phone],
      ["Schedule site visit", "Update CRM and notify team", Building2],
    ],
  },
  {
    name: "Retail & E-commerce",
    icon: MessageCircle,
    heading: "Retail customer journey",
    description: "Support a shopper from product question to order update.",
    steps: [
      ["Product question", "Customer asks about an item", MessageCircle],
      ["Find the right fit", "Share relevant product details", Sparkles],
      ["Send a reminder", "Follow up with consent", MessageCircle],
      ["Order update", "Keep delivery status in context", Truck],
      ["Ask for feedback", "Invite a customer response", Mail],
    ],
  },
  {
    name: "Healthcare",
    icon: HeartPulse,
    heading: "Healthcare appointment journey",
    description:
      "Coordinate timely reminders with a human-led care experience.",
    steps: [
      ["Appointment request", "Capture preferred time", MessageCircle],
      ["Route for review", "Keep staff in the loop", Sparkles],
      ["Confirm details", "Send appointment information", MessageCircle],
      ["Reminder call", "Offer a voice reminder", Phone],
      ["Update the team", "Share status with staff", HeartPulse],
    ],
  },
  {
    name: "Education",
    icon: GraduationCap,
    heading: "Education enquiry journey",
    description: "Help prospective students find the information they need.",
    steps: [
      ["Course enquiry", "Capture learner interests", MessageCircle],
      ["Recommend a path", "Share relevant course details", Sparkles],
      ["Send information", "Follow up through a chosen channel", MessageCircle],
      ["Schedule a call", "Offer a conversation with staff", Phone],
      ["Notify admissions", "Keep the team informed", GraduationCap],
    ],
  },
  {
    name: "Logistics",
    icon: Truck,
    heading: "Logistics update journey",
    description:
      "Keep customers and operations teams connected to delivery updates.",
    steps: [
      ["Shipment event", "Receive a delivery update", Truck],
      ["Check context", "Match the right customer", Sparkles],
      ["Send an update", "Share the delivery status", MessageCircle],
      ["Voice follow-up", "Offer help when needed", Phone],
      ["Update records", "Keep the workflow in sync", Building2],
    ],
  },
] as const;

export function JourneyDemo() {
  const [selectedJourney, setSelectedJourney] = useState(0);
  const [hasRun, setHasRun] = useState(false);
  const journey = journeys[selectedJourney];

  function chooseJourney(index: number) {
    setSelectedJourney(index);
    setHasRun(false);
  }

  return (
    <div className="journey-board" id="journey-board">
      <div
        aria-label="Choose an illustrative industry"
        className="journey-board__tabs"
        role="group"
      >
        {journeys.map(({ icon: Icon, name }, index) => (
          <button
            aria-pressed={selectedJourney === index}
            className={
              selectedJourney === index
                ? "journey-board__tab journey-board__tab--active"
                : "journey-board__tab"
            }
            key={name}
            onClick={() => chooseJourney(index)}
            type="button"
          >
            <Icon aria-hidden="true" size={14} /> {name}
          </button>
        ))}
      </div>
      <section aria-label={journey.name} className="journey-board__content">
        <div className="journey-board__intro">
          <div>
            <h3>{journey.heading}</h3>
            <p>{journey.description}</p>
          </div>
          <button
            aria-live="polite"
            className="button button--primary journey-board__run"
            onClick={() => setHasRun((current) => !current)}
            type="button"
          >
            <Play aria-hidden="true" fill="currentColor" size={13} />
            {hasRun ? "Simulation complete" : "Run simulation"}
          </button>
        </div>
        <ol
          className={
            hasRun ? "journey-steps journey-steps--complete" : "journey-steps"
          }
        >
          {journey.steps.map(([title, detail, Icon], index) => (
            <li key={title}>
              <span className="journey-steps__icon">
                <Icon aria-hidden="true" size={17} />
              </span>
              <strong>{title}</strong>
              <p>{detail}</p>
              {index < journey.steps.length - 1 ? (
                <span aria-hidden="true" className="journey-steps__connector">
                  →
                </span>
              ) : null}
            </li>
          ))}
        </ol>
        <div className="journey-board__status">
          <span>
            <i />{" "}
            {hasRun
              ? "Demo simulation complete · No messages were sent"
              : "Ready to simulate · No live messages or calls"}
          </span>
          <button onClick={() => setHasRun(false)} type="button">
            <RotateCcw size={12} /> Reset
          </button>
        </div>
      </section>
      <p className="journey-board__note">
        <Check size={12} /> Illustrative concept only. No live messaging or
        calling is connected.
      </p>
    </div>
  );
}
