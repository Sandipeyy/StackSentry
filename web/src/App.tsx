import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  Activity,
  AlertCircle,
  Bell,
  ArrowDownRight,
  ArrowUpRight,
  Check,
  CircleHelp,
  ExternalLink,
  Globe2,
  KeyRound,
  LoaderCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
  Zap,
} from "lucide-react";

type Monitor = {
  id: number;
  name: string;
  url: string;
  monitor_type: string;
  target_config: Record<string, unknown>;
  interval_seconds: number;
  enabled: boolean;
  failure_threshold: number;
  recovery_threshold: number;
};
type Result = {
  monitor_id: number;
  checked_at: string;
  success: boolean;
  status_code: number | null;
  response_time_ms: number;
  error: string | null;
  failure_type: string | null;
};
type StatusPage = { id: number; title: string; slug: string; description: string; monitor_count: number };
type NotificationDelivery = { id: number; channel: string; event_type: string; monitor_id: number; status: string; attempts: number; error: string | null; delivered_at: string | null; created_at: string };
type Incident = {
  id: number;
  monitor_id: number;
  name: string;
  url: string;
  opened_at: string;
  reason: string;
  failure_count: number;
};

const API = "/api/v1";

function App() {
  const [rememberDevice, setRememberDevice] = useState(() => window.localStorage.getItem("stacksentry-remember-device") === "true");
  const [apiKey, setApiKey] = useState(() => window.localStorage.getItem("stacksentry-remember-device") === "true" ? window.localStorage.getItem("stacksentry-api-key") ?? "" : "");
  const [connected, setConnected] = useState(false);
  const [monitors, setMonitors] = useState<Monitor[]>([]);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [statusPages, setStatusPages] = useState<StatusPage[]>([]);
  const [deliveries, setDeliveries] = useState<NotificationDelivery[]>([]);
  const [deliveriesLoading, setDeliveriesLoading] = useState(false);
  const [showStatusPage, setShowStatusPage] = useState(false);
  const [latest, setLatest] = useState<Record<number, Result>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [activeSection, setActiveSection] = useState("overview");
  const [monitorQuery, setMonitorQuery] = useState("");
  const [monitorFilter, setMonitorFilter] = useState<"all" | "up" | "down" | "unknown">("all");
  const [selectedMonitorId, setSelectedMonitorId] = useState<number | null>(null);
  const [monitorHistory, setMonitorHistory] = useState<Result[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [expandedIncidentId, setExpandedIncidentId] = useState<number | null>(null);

  useEffect(() => {
    const sectionIds = ["overview", "monitors", "status-pages", "incidents", "notifications"];
    const updateActiveSection = () => {
      const marker = window.scrollY + 150;
      let current = "overview";
      for (const id of sectionIds) {
        const section = document.getElementById(id);
        if (section && section.offsetTop <= marker) current = id;
      }
      setActiveSection(current);
    };

    updateActiveSection();
    window.addEventListener("scroll", updateActiveSection, { passive: true });
    return () => window.removeEventListener("scroll", updateActiveSection);
  }, [connected]);

  const request = useCallback(async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
    const response = await fetch(`${API}${path}`, {
      ...init,
      headers: {
        "X-API-Key": apiKey,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail ?? `Request failed (${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }, [apiKey]);

  const refresh = useCallback(async () => {
    if (!apiKey.trim()) return;
    setLoading(true);
    setError("");
    try {
      const [monitorRows, incidentRows, pageRows, deliveryRows] = await Promise.all([
        request<Monitor[]>("/monitors"),
        request<Incident[]>("/incidents/open"),
        request<StatusPage[]>("/status-pages"),
        request<NotificationDelivery[]>("/notifications/deliveries?limit=50"),
      ]);
      setMonitors(monitorRows);
      setIncidents(incidentRows);
      setStatusPages(pageRows);
      setDeliveries(deliveryRows);
      const checks = await Promise.all(
        monitorRows.map(async (monitor) => {
          try {
            const history = await request<Result[]>(`/monitors/${monitor.id}/history?limit=1`);
            return [monitor.id, history[0]] as const;
          } catch {
            return [monitor.id, undefined] as const;
          }
        }),
      );
      setLatest(Object.fromEntries(checks.filter((entry): entry is readonly [number, Result] => Boolean(entry[1]))));
      setConnected(true);
      if (rememberDevice) {
        window.localStorage.setItem("stacksentry-remember-device", "true");
        window.localStorage.setItem("stacksentry-api-key", apiKey);
      } else {
        window.localStorage.removeItem("stacksentry-api-key");
        window.localStorage.setItem("stacksentry-remember-device", "false");
      }
    } catch (cause) {
      setConnected(false);
      setError(cause instanceof Error ? cause.message : "Unable to connect to StackSentry");
    } finally {
      setLoading(false);
    }
  }, [apiKey, rememberDevice, request]);

  useEffect(() => {
    if (rememberDevice && apiKey && !connected) void refresh();
  }, []);

  const visibleMonitors = useMemo(() => {
    const query = monitorQuery.trim().toLowerCase();
    return monitors.filter((monitor) => {
      const result = latest[monitor.id];
      const state = !result ? "unknown" : result.success ? "up" : "down";
      const matchesFilter = monitorFilter === "all" || state === monitorFilter;
      const matchesQuery = !query || `${monitor.name} ${monitor.url} ${monitor.monitor_type}`.toLowerCase().includes(query);
      return matchesFilter && matchesQuery;
    });
  }, [latest, monitorFilter, monitorQuery, monitors]);

  const stats = useMemo(() => {
    const online = monitors.filter((monitor) => latest[monitor.id]?.success).length;
    const down = monitors.filter((monitor) => latest[monitor.id] && !latest[monitor.id].success).length;
    return { total: monitors.length, online, down, incidents: incidents.length };
  }, [incidents.length, latest, monitors]);

  async function openMonitorDetails(monitor: Monitor) {
    setSelectedMonitorId(monitor.id);
    setHistoryLoading(true);
    setError("");
    try {
      const rows = await request<Result[]>(`/monitors/${monitor.id}/history?limit=20`);
      setMonitorHistory(rows);
    } catch (cause) {
      setMonitorHistory([]);
      setError(cause instanceof Error ? cause.message : "Could not load monitor history");
    } finally {
      setHistoryLoading(false);
    }
  }

  async function runCheck(id: number) {
    setBusyId(id);
    setError("");
    try {
      const result = await request<Result>(`/monitors/${id}/check`, { method: "POST" });
      setLatest((current) => ({ ...current, [id]: result }));
      const [open, recentDeliveries] = await Promise.all([
        request<Incident[]>("/incidents/open"),
        request<NotificationDelivery[]>("/notifications/deliveries?limit=50"),
      ]);
      setIncidents(open);
      setDeliveries(recentDeliveries);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Check failed");
    } finally {
      setBusyId(null);
    }
  }

  async function removeMonitor(id: number) {
    if (!window.confirm("Delete this monitor and its stored history?")) return;
    try {
      await request<void>(`/monitors/${id}`, { method: "DELETE" });
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete monitor");
    }
  }

  async function addMonitor(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await request<Monitor>("/monitors", {
        method: "POST",
        body: JSON.stringify({
          name: form.get("name"),
          url: form.get("url") || null,
          monitor_type: form.get("monitor_type"),
          target_port: form.get("target_port") ? Number(form.get("target_port")) : null,
          expected_ip: form.get("expected_ip") || null,
          heartbeat_timeout_seconds: form.get("heartbeat_timeout_seconds") ? Number(form.get("heartbeat_timeout_seconds")) : null,
          interval_seconds: Number(form.get("interval")),
          timeout_seconds: 10,
          expected_status_codes: [200],
          failure_threshold: 3,
          recovery_threshold: 2,
        }),
      });
      setShowAdd(false);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not add monitor");
    }
  }


  async function addStatusPage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const monitorIds = form.getAll("monitor_ids").map(Number);
    try {
      await request<StatusPage>("/status-pages", {
        method: "POST",
        body: JSON.stringify({
          title: form.get("title"),
          slug: form.get("slug"),
          description: form.get("description") || "",
          monitor_ids: monitorIds,
        }),
      });
      setShowStatusPage(false);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create status page");
    }
  }

  async function removeStatusPage(id: number) {
    if (!window.confirm("Delete this public status page?")) return;
    try {
      await request<void>(`/status-pages/${id}`, { method: "DELETE" });
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete status page");
    }
  }

  if (!connected) {
    return (
      <main className="connect-screen">
        <div className="connect-card">
          <div className="brand-mark"><Activity size={23} /></div>
          <span className="eyebrow">SELF-HOSTED MONITORING</span>
          <h1>Welcome to <span>StackSentry</span></h1>
          <p>Connect to your StackSentry instance to inspect monitor health, recent checks and active incidents.</p>
          <label htmlFor="api-key">API key</label>
          <div className="key-field"><KeyRound size={17} /><input id="api-key" type="password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder="Paste your STACKSENTRY_API_KEY" autoComplete="off" /></div>
          {error && <div className="error-line"><AlertCircle size={15} />{error}</div>}
          <label className="remember-option"><input type="checkbox" checked={rememberDevice} onChange={(event) => setRememberDevice(event.target.checked)} /> <span><strong>Remember this device</strong><small>Keep this API key on this browser and reconnect automatically.</small></span></label>
          <button className="primary full" disabled={!apiKey.trim() || loading} onClick={() => void refresh()}>
            {loading ? <LoaderCircle className="spin" size={17} /> : <ShieldCheck size={17} />} Connect instance
          </button>
          <div className="secure-note"><ShieldCheck size={14} /> {rememberDevice ? "The key is saved only on this browser when connection succeeds." : "The key stays in this tab and is not saved to browser storage."}</div>
        </div>
        <footer>STACKSENTRY <span>·</span> OPEN-SOURCE MONITORING</footer>
      </main>
    );
  }

  return (
    <div className="app-shell">\n      <a className="skip-link" href="#overview">Skip to main content</a>
      <aside className="sidebar" aria-label="Main navigation">
        <a className="brand" href="#"><span className="brand-mark"><Activity size={20} /></span><span>StackSentry<small>MONITORING</small></span></a>
        <div className="side-label">WORKSPACE</div>
        <a className={`side-link ${activeSection === "overview" ? "active" : ""}`} href="#overview"><Activity size={17} />Overview</a>
        <a className={`side-link ${activeSection === "monitors" ? "active" : ""}`} href="#monitors"><Globe2 size={17} />Monitors <span>{monitors.length}</span></a>
        <a className={`side-link ${activeSection === "incidents" ? "active" : ""}`} href="#incidents"><AlertCircle size={17} />Incidents <span>{incidents.length}</span></a>
        <a className={`side-link ${activeSection === "notifications" ? "active" : ""}`} href="#notifications"><Bell size={17} />Notifications <span>{deliveries.length}</span></a>
        <a className={`side-link ${activeSection === "status-pages" ? "active" : ""}`} href="#status-pages"><Globe2 size={17} />Status pages <span>{statusPages.length}</span></a>
        <div className="sidebar-bottom">
          <div className="connection"><span className="pulse-dot" /> API connected</div>
          <button className="side-action" onClick={() => { setConnected(false); setApiKey(""); window.localStorage.removeItem("stacksentry-api-key"); window.localStorage.setItem("stacksentry-remember-device", "false"); setRememberDevice(false); }}><KeyRound size={15} /> Disconnect</button>
          <div className="version">PRE-RELEASE BUILD</div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div><div className="breadcrumb">Workspace <span>/</span> Overview</div><h1>Monitoring overview</h1></div>
          <div className="top-actions">
            <button className="icon-button" aria-label="Refresh data" onClick={() => void refresh()} disabled={loading}><RefreshCw size={17} className={loading ? "spin" : ""} /></button>
            <button className="primary" onClick={() => setShowAdd(true)}><Plus size={17} /> Add monitor</button>
          </div>
        </header>

        {error && <div className="notice"><AlertCircle size={16} />{error}<button onClick={() => setError("")} aria-label="Dismiss"><X size={15} /></button></div>}

        <section className="stats-grid" id="overview">
          <Stat label="Total monitors" value={stats.total} icon={<Globe2 />} detail="Configured endpoints" />
          <Stat label="Operational" value={stats.online} icon={<ArrowUpRight />} detail="Latest check succeeded" tone="good" />
          <Stat label="Failing" value={stats.down} icon={<ArrowDownRight />} detail="Latest check failed" tone="bad" />
          <Stat label="Open incidents" value={stats.incidents} icon={<AlertCircle />} detail="Awaiting recovery" tone={stats.incidents ? "bad" : "neutral"} />
        </section>

        <section className="panel" id="monitors">
          <div className="panel-heading"><div><h2>Monitors</h2><p>Live view of your tracked endpoints</p></div><span className="count-pill">{visibleMonitors.length} of {monitors.length} shown</span></div>
          {monitors.length === 0 ? (
            <div className="empty"><div className="empty-icon"><Globe2 size={22} /></div><h3>No monitors yet</h3><p>Add an endpoint to start collecting availability and response-time data.</p><button className="secondary" onClick={() => setShowAdd(true)}><Plus size={16} /> Add your first monitor</button></div>
          ) : (
            <>
            <div className="monitor-tools">
              <label className="monitor-search"><span className="sr-only">Search monitors</span><input value={monitorQuery} onChange={(event) => setMonitorQuery(event.target.value)} placeholder="Search by name, URL or type…" /></label>
              <div className="monitor-filters" role="group" aria-label="Filter monitors by status">
                {(["all", "up", "down", "unknown"] as const).map((filter) => <button key={filter} type="button" className={monitorFilter === filter ? "selected" : ""} aria-pressed={monitorFilter === filter} onClick={() => setMonitorFilter(filter)}>{filter === "all" ? "All" : filter === "up" ? "Operational" : filter === "down" ? "Failing" : "No checks"}</button>)}
              </div>
            </div>
            {visibleMonitors.length === 0 ? <div className="filter-empty"><strong>No matching monitors</strong><p>Try another search term or status filter.</p><button className="text-button" onClick={() => { setMonitorQuery(""); setMonitorFilter("all"); }}>Clear filters</button></div> : <div className="table-wrap"><table><thead><tr><th>MONITOR</th><th>STATUS</th><th>RESPONSE</th><th>LAST CHECK</th><th>INTERVAL</th><th /></tr></thead><tbody>
              {visibleMonitors.map((monitor) => {
                const result = latest[monitor.id];
                const state = !result ? "unknown" : result.success ? "up" : "down";
                return <tr key={monitor.id}>
                  <td><button type="button" className="monitor-name monitor-name-button" onClick={() => void openMonitorDetails(monitor)}>{monitor.name} <small>{monitor.monitor_type.toUpperCase()}</small></button><a className="monitor-url" href={monitor.monitor_type === "http" ? monitor.url : undefined} target="_blank" rel="noreferrer">{monitor.url}<ExternalLink size={11} /></a></td>
                  <td><span className={`status ${state}`}><i />{state === "unknown" ? "No checks" : state === "up" ? "Operational" : "Failing"}</span></td>
                  <td className="mono">{result ? `${Math.round(result.response_time_ms)} ms` : "—"}</td>
                  <td className="muted">{result ? relativeTime(result.checked_at) : "Never"}</td>
                  <td className="muted">{monitor.interval_seconds}s</td>
                  <td><div className="row-actions"><button title="Run check" aria-label={`Run check for ${monitor.name}`} disabled={busyId === monitor.id} onClick={() => void runCheck(monitor.id)}>{busyId === monitor.id ? <LoaderCircle className="spin" size={16} /> : <Zap size={16} />}</button><button title="Delete monitor" aria-label={`Delete ${monitor.name}`} onClick={() => void removeMonitor(monitor.id)}><Trash2 size={15} /></button></div></td>
                </tr>;
              })}
            </tbody></table></div>}
            </>
          )}
        </section>

        {selectedMonitorId !== null && (() => {
          const selected = monitors.find((item) => item.id === selectedMonitorId);
          if (!selected) return null;
          const successful = monitorHistory.filter((item) => item.success).length;
          const average = monitorHistory.length ? Math.round(monitorHistory.reduce((sum, item) => sum + item.response_time_ms, 0) / monitorHistory.length) : 0;
          return <section className="panel detail-panel" id="monitor-details">
            <div className="panel-heading"><div><h2>{selected.name}</h2><p>Recent check history · last {monitorHistory.length} recorded checks</p></div><button className="icon-button" aria-label="Close monitor details" onClick={() => setSelectedMonitorId(null)}><X size={16} /></button></div>
            {historyLoading ? <div className="detail-loading"><LoaderCircle className="spin" size={18} /> Loading check history…</div> : <>
              <div className="detail-stats">
                <div><span>Successful checks</span><strong>{monitorHistory.length ? Math.round(successful / monitorHistory.length * 100) : 0}%</strong></div>
                <div><span>Average response</span><strong>{monitorHistory.length ? `${average} ms` : "—"}</strong></div>
                <div><span>Recorded checks</span><strong>{monitorHistory.length}</strong></div>
              </div>
              {monitorHistory.length > 1 && (() => {
                const ordered = [...monitorHistory].reverse();
                const values = ordered.map((item) => Math.max(0, item.response_time_ms));
                const ceiling = Math.max(...values, 1);
                const points = values.map((value, index) => {
                  const x = 12 + (index / Math.max(values.length - 1, 1)) * 576;
                  const y = 132 - (value / ceiling) * 112;
                  return `${x},${y}`;
                }).join(" ");
                return <div className="response-chart">
                  <div className="response-chart-heading"><div><strong>Response-time trend</strong><span>Recorded checks · oldest to newest</span></div><span className="chart-unit">MS</span></div>
                  <svg viewBox="0 0 600 150" role="img" aria-label={`Response-time trend across ${values.length} checks`} preserveAspectRatio="none">
                    <line x1="12" y1="20" x2="588" y2="20" />
                    <line x1="12" y1="76" x2="588" y2="76" />
                    <line x1="12" y1="132" x2="588" y2="132" />
                    <polyline points={points} />
                  </svg>
                  <div className="chart-range"><span>{Math.round(Math.min(...values))} ms minimum</span><span>{Math.round(Math.max(...values))} ms maximum</span></div>
                </div>;
              })()}
              {monitorHistory.length === 0 ? <div className="filter-empty"><strong>No check history yet</strong><p>Run a check to start building this monitor's history.</p></div> : <div className="history-list">
                {monitorHistory.map((item, index) => <div className="history-row" key={`${item.checked_at}-${index}`}>
                  <span className={`history-state ${item.success ? "up" : "down"}`}><i />{item.success ? "Success" : "Failed"}</span>
                  <span className="mono">{Math.round(item.response_time_ms)} ms</span>
                  <span className="muted">{item.status_code ? `HTTP ${item.status_code}` : item.failure_type || item.error || "—"}</span>
                  <time>{relativeTime(item.checked_at)}</time>
                </div>)}
              </div>}
            </>}
          </section>;
        })()}

        <section className="panel" id="status-pages">
          <div className="panel-heading">
            <div><h2>Public status pages</h2><p>Share a read-only view of selected monitor health</p></div>
            <button className="secondary" onClick={() => setShowStatusPage(true)} disabled={monitors.length === 0}><Plus size={15} /> Create page</button>
          </div>
          {statusPages.length === 0 ? (
            <div className="empty"><h3>No public pages</h3><p>Create a page and choose which monitors visitors can see.</p></div>
          ) : (
            <div className="incident-list">{statusPages.map((page) => (
              <div className="incident" key={page.id}>
                <div className="incident-symbol"><Globe2 size={16} /></div>
                <div className="incident-copy"><strong>{page.title}</strong><p>{page.monitor_count} monitors · /status/{page.slug}</p>
                  <a className="monitor-url" href={`/status/${page.slug}`} target="_blank" rel="noreferrer">Open public status data <ExternalLink size={11} /></a>
                </div>
                <div className="row-actions"><button title="Delete status page" aria-label={`Delete ${page.title}`} onClick={() => void removeStatusPage(page.id)}><Trash2 size={15} /></button></div>
              </div>
            ))}</div>
          )}
        </section>

        <section className="panel" id="incidents">
          <div className="panel-heading"><div><h2>Active incidents</h2><p>Issues that have crossed their failure threshold</p></div><span className={`count-pill ${incidents.length ? "critical" : ""}`}>{incidents.length} open</span></div>
          {incidents.length === 0 ? <div className="incident-clear"><span><Check size={17} /></span><div><strong>All clear</strong><p>No active incidents at the moment.</p></div></div> : <div className="incident-list">{incidents.map((incident) => {
            const expanded = expandedIncidentId === incident.id;
            const monitor = monitors.find((item) => item.id === incident.monitor_id);
            return <article className={`incident incident-card ${expanded ? "expanded" : ""}`} key={incident.id}>
              <div className="incident-symbol"><AlertCircle size={17} /></div>
              <div className="incident-copy">
                <div className="incident-title-row"><strong>{incident.name}</strong><span className="status down"><i />Open</span></div>
                <p>{incident.reason}</p>
                <small>Opened <time dateTime={incident.opened_at} title={new Date(incident.opened_at).toLocaleString()}>{relativeTime(incident.opened_at)}</time> · {incident.failure_count} consecutive failures</small>
                {expanded && <div className="incident-details">
                  <div><span>Incident ID</span><strong>#{incident.id}</strong></div>
                  <div><span>Monitor</span><strong>{incident.name}</strong></div>
                  <div><span>Opened at</span><strong>{new Date(incident.opened_at).toLocaleString()}</strong></div>
                  <div><span>Target</span><strong>{incident.url}</strong></div>
                  <button type="button" className="text-button incident-monitor-link" disabled={!monitor} onClick={() => monitor && void openMonitorDetails(monitor)}>View monitor history <ExternalLink size={12} /></button>
                </div>}
              </div>
              <button type="button" className="incident-toggle" aria-expanded={expanded} aria-label={`${expanded ? "Hide" : "Show"} details for incident ${incident.id}`} onClick={() => setExpandedIncidentId(expanded ? null : incident.id)}>{expanded ? "Hide details" : "Details"}</button>
            </article>;
          })}</div>}
        </section>
        <section className="panel" id="notifications">
          <div className="panel-heading"><div><h2>Notification delivery</h2><p>Recent incident alerts sent to configured channels</p></div><button className="icon-button" aria-label="Refresh notification history" disabled={deliveriesLoading || loading} onClick={async () => { setDeliveriesLoading(true); try { setDeliveries(await request<NotificationDelivery[]>("/notifications/deliveries?limit=50")); } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load notification history"); } finally { setDeliveriesLoading(false); } }}><RefreshCw size={15} className={deliveriesLoading ? "spin" : ""} /></button></div>
          {deliveries.length === 0 ? <div className="filter-empty"><strong>No notification deliveries recorded</strong><p>Delivery attempts will appear here when an incident opens or is resolved and a notification channel is configured.</p></div> : <div className="delivery-list" role="list" aria-label="Recent notification deliveries">
            <div className="delivery-header"><span>CHANNEL / EVENT</span><span>STATUS</span><span>ATTEMPTS</span><span>TIME</span></div>
            {deliveries.map((delivery) => <article className="delivery-row" key={delivery.id} role="listitem">
              <div className="delivery-channel"><strong>{delivery.channel.toUpperCase()}</strong><span>{delivery.event_type}</span>{delivery.error && <small title={delivery.error}>{delivery.error}</small>}</div>
              <span className={`delivery-status ${delivery.status === "delivered" ? "success" : "failed"}`}><i />{delivery.status}</span>
              <span className="mono">{delivery.attempts} / 3</span>
              <time title={new Date(delivery.created_at).toLocaleString()}>{relativeTime(delivery.created_at)}</time>
            </article>)}
          </div>}
        </section>

        <footer className="main-footer"><span>StackSentry <b>PRE-RELEASE</b></span><span><CircleHelp size={13} /> Monitoring data from your instance</span></footer>
      </main>


      {showStatusPage && <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setShowStatusPage(false); }}>
        <form className="modal" onSubmit={(event) => void addStatusPage(event)}>
          <div className="modal-heading"><div><h2>Create status page</h2><p>Choose the monitors that are safe to show publicly.</p></div>
            <button type="button" className="icon-button" onClick={() => setShowStatusPage(false)}><X size={17} /></button>
          </div>
          <label>Page title<input name="title" required maxLength={100} placeholder="Production status" /></label>
          <label>URL slug<input name="slug" required minLength={3} maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" placeholder="production" /></label>
          <label>Description<input name="description" maxLength={500} placeholder="Live service health" /></label>
          <label>Visible monitors<select name="monitor_ids" multiple required size={Math.min(monitors.length, 6)}>
            {monitors.map((monitor) => <option key={monitor.id} value={monitor.id}>{monitor.name}</option>)}
          </select></label>
          <div className="modal-note">Only monitor names, types, status, latest check time, response time and active incident summaries are public. Monitor URLs and configuration remain private.</div>
          <div className="modal-actions"><button type="button" className="secondary" onClick={() => setShowStatusPage(false)}>Cancel</button><button type="submit" className="primary"><Plus size={16} /> Create page</button></div>
        </form>
      </div>}

      {showAdd && <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setShowAdd(false); }}><form className="modal" onSubmit={(event) => void addMonitor(event)}><div className="modal-heading"><div><h2>Add monitor</h2><p>Track an HTTP endpoint, DNS record, TCP port, TLS certificate or scheduled-job heartbeat.</p></div><button type="button" className="icon-button" onClick={() => setShowAdd(false)}><X size={17} /></button></div><label>Display name<input name="name" required maxLength={100} placeholder="Production website" /></label><label>Monitor type<select name="monitor_type" defaultValue="http"><option value="http">HTTP / HTTPS</option><option value="dns">DNS</option><option value="tcp">TCP port</option><option value="tls">TLS certificate</option><option value="heartbeat">Heartbeat</option></select></label><label>URL or hostname<input name="url" placeholder="https://example.com/health or example.com" /></label><label>TCP / TLS port<input name="target_port" type="number" min="1" max="65535" placeholder="443" /></label><label>Expected DNS IP (optional)<input name="expected_ip" placeholder="1.1.1.1" /></label><label>Heartbeat timeout (seconds)<input name="heartbeat_timeout_seconds" type="number" min="10" placeholder="120" /></label><label>Check interval<select name="interval" defaultValue="60"><option value="30">30 seconds</option><option value="60">1 minute</option><option value="120">2 minutes</option><option value="300">5 minutes</option><option value="600">10 minutes</option></select></label><div className="modal-note">Uses 3 consecutive failures to open an incident and 2 successful checks to resolve it.</div><div className="modal-actions"><button type="button" className="secondary" onClick={() => setShowAdd(false)}>Cancel</button><button type="submit" className="primary"><Plus size={16} /> Create monitor</button></div></form></div>}
    </div>
  );
}

function Stat({ label, value, icon, detail, tone = "neutral" }: { label: string; value: number; icon: ReactNode; detail: string; tone?: string }) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><span className={`stat-icon ${tone}`}>{icon}</span></div><div className="stat-value">{value}</div><div className="stat-detail">{detail}</div></div>;
}
function relativeTime(value: string) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export default App;