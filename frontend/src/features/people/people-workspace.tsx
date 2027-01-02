"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import type { Workspace } from "@/features/workspaces/workspace-api";
import { peopleApi, peopleError, stages, type Contact, type ContactFields, type Lead, type LeadFields, type Stage } from "./people-api";
import "./people.css";

type Props = { workspace: Workspace; token: string; parentBusy: boolean; onDirty: (value: boolean) => void; onBusy: (value: boolean) => void };
type Editor = { kind: "contact"; existing: Contact | null; fields: ContactFields } |
  { kind: "lead"; existing: Lead | null; fields: LeadFields; contactId: string };
const newContact: ContactFields = { display_name: "", company: "", email: null, phone_number: null };
const newLead: LeadFields = { title: "", stage: "new", notes: "" };
const contactFields = (c: Contact): ContactFields => ({ display_name: c.display_name, company: c.company, email: c.email, phone_number: c.phone_number });
const leadFields = (l: Lead): LeadFields => ({ title: l.title, stage: l.stage, notes: l.notes });

export function PeopleWorkspace({ workspace, token, parentBusy, onDirty, onBusy }: Props) {
  const [tab, setTab] = useState<"contacts" | "leads">("contacts");
  const [filter, setFilter] = useState<Contact | null>(null);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [next, setNext] = useState<number | null>(null);
  const [rows, setRows] = useState<(Contact | Lead)[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [linkedContact, setLinkedContact] = useState<Contact | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const pendingKey = useRef<{ payload: string; key: string } | null>(null);
  const locked = useRef(false);
  const writable = workspace.role !== "member";
  const disabled = busy || parentBusy;
  const org = workspace.id;

  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  useEffect(() => {
    let active = true;
    const result = tab === "contacts" ? peopleApi.contacts(token, org, offset, q) :
      peopleApi.leads(token, org, offset, q, filter?.id);
    result.then((page) => {
      if (active) { setRows(page.items); setNext(page.next_offset); setLoading(false); }
    }).catch((reason: unknown) => {
      if (active) { setRows([]); setNext(null); setError(peopleError(reason)); setLoading(false); }
    });
    return () => { active = false; };
  }, [tab, filter, token, org, offset, q, refresh]);

  function canLeave() { return !disabled && (!dirty || window.confirm("Discard unsaved customer changes?")); }
  function clearEditor() { setEditor(null); setLinkedContact(null); setDirty(false); pendingKey.current = null; }
  function resetList() { setRows([]); setNext(null); setLoading(true); setOffset(0); setSearch(""); setQ(""); setError(""); setNotice(""); }
  function switchTab(value: "contacts" | "leads", contact: Contact | null = null) {
    if (!canLeave()) return;
    clearEditor(); resetList(); setTab(value); setFilter(contact); setRefresh((n) => n + 1);
  }
  function editContact(item: Contact | null) {
    if (!canLeave()) return;
    clearEditor(); setError(""); setNotice("");
    setEditor({ kind: "contact", existing: item, fields: item ? contactFields(item) : { ...newContact } });
  }
  async function editLead(item: Lead) {
    if (!canLeave() || locked.current) return;
    clearEditor(); setError(""); setNotice(""); locked.current = true; setBusy(true);
    try {
      const contact = filter?.id === item.contact_id ? filter : await peopleApi.getContact(token, org, item.contact_id);
      setLinkedContact(contact);
      setEditor({ kind: "lead", existing: item, fields: leadFields(item), contactId: item.contact_id });
    } catch (reason) { setError(peopleError(reason)); }
    finally { locked.current = false; setBusy(false); }
  }
  function createLead(contact: Contact) {
    if (!canLeave()) return;
    resetList(); clearEditor(); setTab("leads"); setFilter(contact); setLinkedContact(contact);
    setEditor({ kind: "lead", existing: null, fields: { ...newLead }, contactId: contact.id });
    setRefresh((n) => n + 1);
  }
  function updateContact(fields: ContactFields) {
    if (editor?.kind === "contact") { setEditor({ ...editor, fields }); setDirty(true); }
  }
  function updateLead(fields: LeadFields) {
    if (editor?.kind === "lead") { setEditor({ ...editor, fields }); setDirty(true); }
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!editor || !writable || disabled || locked.current) return;
    if (editor.kind === "contact" && !editor.fields.email?.trim() && !editor.fields.phone_number?.trim()) {
      setError("Enter an email address or phone number."); return;
    }
    locked.current = true; setBusy(true); setError(""); setNotice("");
    try {
      const payload = JSON.stringify(editor);
      if (pendingKey.current?.payload !== payload) pendingKey.current = { payload, key: crypto.randomUUID() };
      const key = pendingKey.current.key;
      if (editor.kind === "contact") {
        const fields = { ...editor.fields, display_name: editor.fields.display_name.trim(), company: editor.fields.company.trim(),
          email: editor.fields.email?.trim() || null, phone_number: editor.fields.phone_number?.trim() || null };
        const item = await peopleApi.saveContact(token, org, fields, editor.existing, key);
        setEditor({ kind: "contact", existing: item, fields: contactFields(item) });
      } else {
        const item = await peopleApi.saveLead(token, org, editor.fields, editor.contactId, editor.existing, key);
        setEditor({ kind: "lead", existing: item, fields: leadFields(item), contactId: item.contact_id });
      }
      pendingKey.current = null; setDirty(false); setNotice("Saved."); setLoading(true); setRefresh((n) => n + 1);
    } catch (reason) { setError(peopleError(reason)); }
    finally { locked.current = false; setBusy(false); }
  }
  function searchList(event: FormEvent) {
    event.preventDefault();
    setError(""); setRows([]); setLoading(true); setOffset(0); setQ(search.trim()); setRefresh((n) => n + 1);
  }
  function movePage(value: number) {
    setRows([]); setError(""); setLoading(true); setOffset(value);
  }

  return (
    <section className="people-page">
      <header><h1>Customers</h1><p>Manage your customer directory and associated leads.</p></header>
      <div className="people-tabs" role="group" aria-label="Customer sections">
        <button type="button" aria-pressed={tab === "contacts"} disabled={disabled} onClick={() => switchTab("contacts")}>Customer directory</button>
        <button type="button" aria-pressed={tab === "leads"} disabled={disabled} onClick={() => switchTab("leads")}>Leads</button>
      </div>
      {error && <p role="alert" className="people-error">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!writable && <p>Read-only access for your workspace role.</p>}
      <div className="people-layout">
        <section className="people-panel">
          <div className="people-heading"><h2>{tab === "contacts" ? "Customer directory" : "Associated leads"}</h2>
            {writable && (tab === "contacts" ?
              <button disabled={disabled} onClick={() => editContact(null)}>Add customer</button> :
              filter && <button disabled={disabled} onClick={() => createLead(filter)}>Add lead</button>)}
          </div>
          {tab === "leads" && filter && <p>For {filter.display_name} <button disabled={disabled} onClick={() => switchTab("leads")}>All leads</button></p>}
          {tab === "leads" && !filter && writable && <p>Select a customer in Customer directory to add a lead.</p>}
          <form className="people-search" onSubmit={searchList}>
            <input aria-label={tab === "contacts" ? "Search customers" : "Search leads"} value={search} maxLength={80} disabled={disabled} onChange={(e) => setSearch(e.target.value)} placeholder={tab === "contacts" ? "Search customers" : "Search leads"} />
            <button disabled={disabled || loading} type="submit">Search</button>
          </form>
          <button disabled={disabled || loading} onClick={() => { if (canLeave()) { clearEditor(); setError(""); setLoading(true); setRefresh((n) => n + 1); } }}>Refresh list</button>
          {loading ? <p role="status">Loading…</p> : rows.length === 0 ? <p>{tab === "contacts" ? "No customers found." : "No leads found."}</p> :
            <ul className="people-list">{rows.map((item) => (
              <li key={item.id}>
                <button disabled={disabled} aria-pressed={editor?.existing?.id === item.id} onClick={() => "display_name" in item ? editContact(item) : void editLead(item)}>
                  <strong>{"display_name" in item ? item.display_name : item.title}</strong>
                  <small>{"display_name" in item ? item.email ?? item.phone_number : item.stage}</small>
                </button>
              </li>
            ))}</ul>}
          <div className="people-pages">
            <button disabled={disabled || loading || offset === 0} onClick={() => movePage(Math.max(0, offset - 25))}>Previous</button>
            <button disabled={disabled || loading || next === null || next > 10000} onClick={() => { if (next !== null) movePage(next); }}>Next</button>
          </div>
        </section>
        <section className="people-panel">
          {!editor ? <p>Select a customer or lead to see its details.</p> :
            <form className="people-editor" onSubmit={save}>
              <h2>{editor.kind === "contact" ? (editor.existing ? "Customer details" : "New customer") : (editor.existing ? "Lead details" : "New lead")}</h2>
              {editor.kind === "contact" ? <>
                <label>Name<input required maxLength={120} disabled={disabled || !writable} value={editor.fields.display_name} onChange={(e) => updateContact({ ...editor.fields, display_name: e.target.value })} /></label>
                <label>Email<input type="email" maxLength={254} disabled={disabled || !writable} value={editor.fields.email ?? ""} onChange={(e) => updateContact({ ...editor.fields, email: e.target.value })} /></label>
                <label>Phone (international format)<input type="tel" placeholder="+91…" maxLength={16} disabled={disabled || !writable} value={editor.fields.phone_number ?? ""} onChange={(e) => updateContact({ ...editor.fields, phone_number: e.target.value })} /></label>
                <label>Company<input maxLength={120} disabled={disabled || !writable} value={editor.fields.company} onChange={(e) => updateContact({ ...editor.fields, company: e.target.value })} /></label>
                {editor.existing && <p>Outreach consent: not verified</p>}
              </> : <>
                <p>Customer: {linkedContact?.display_name}</p>
                <label>Lead title<input required maxLength={160} disabled={disabled || !writable} value={editor.fields.title} onChange={(e) => updateLead({ ...editor.fields, title: e.target.value })} /></label>
                <label>Stage<select disabled={disabled || !writable} value={editor.fields.stage} onChange={(e) => updateLead({ ...editor.fields, stage: e.target.value as Stage })}>{stages.map((stage) => <option key={stage} value={stage}>{stage.charAt(0).toUpperCase() + stage.slice(1)}</option>)}</select></label>
                <label>Notes<textarea maxLength={2000} rows={5} disabled={disabled || !writable} value={editor.fields.notes} onChange={(e) => updateLead({ ...editor.fields, notes: e.target.value })} /></label>
              </>}
              <div className="people-actions">
                {writable && <button type="submit" disabled={disabled}>{busy ? "Saving…" : "Save"}</button>}
                <button type="button" disabled={disabled} onClick={() => { if (canLeave()) clearEditor(); }}>Close</button>
                {editor.kind === "contact" && editor.existing && <>
                  <button type="button" disabled={disabled || dirty} onClick={() => switchTab("leads", editor.existing)}>View leads</button>
                  {writable && <button type="button" disabled={disabled || dirty} onClick={() => { if (editor.existing) createLead(editor.existing); }}>Create lead</button>}
                </>}
              </div>
            </form>}
        </section>
      </div>
    </section>
  );
}
