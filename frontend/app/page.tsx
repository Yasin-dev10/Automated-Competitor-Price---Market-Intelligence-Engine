"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Bell,
  Download,
  KeyRound,
  LinkIcon,
  Play,
  RefreshCcw,
  Settings,
  ShieldCheck,
  Users
} from "lucide-react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import {
  AlertRule,
  CompetitorTarget,
  DashboardSummary,
  HistoryRow,
  MatrixRow,
  createAlertRule,
  createCompetitorTarget,
  dispatchScraper,
  getAlertRules,
  getCompetitorTargets,
  getDashboardSummary,
  getPriceHistory
} from "../lib/api";

type Tab = "overview" | "matrix" | "trends" | "alerts" | "settings";

const tabs: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "matrix", label: "Matrix" },
  { id: "trends", label: "Trends" },
  { id: "alerts", label: "Alerts" },
  { id: "settings", label: "Settings" }
];

const colors = ["#0f766e", "#2563eb", "#b7791f", "#b91c1c", "#6d28d9", "#475569"];

function money(value?: number | null, currency = "USD") {
  if (value == null) return "-";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 2
  }).format(Number(value));
}

function dateLabel(value?: string | null) {
  if (!value) return "-";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

function Card({
  children,
  className = ""
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return <div className={`rounded-lg border border-line bg-white ${className}`}>{children}</div>;
}

function IconButton({
  title,
  onClick,
  children
}: {
  title: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      className="focus-ring grid h-9 w-9 place-items-center rounded-md border border-line bg-white text-ink hover:border-teal hover:text-teal"
    >
      {children}
    </button>
  );
}

export default function DashboardPage() {
  const [tab, setTab] = useState<Tab>("overview");
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [targets, setTargets] = useState<CompetitorTarget[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [dispatching, setDispatching] = useState(false);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [summaryData, historyData, targetData, ruleData] = await Promise.all([
        getDashboardSummary(),
        getPriceHistory(30),
        getCompetitorTargets(),
        getAlertRules()
      ]);
      setSummary(summaryData);
      setHistory(historyData.data);
      setTargets(targetData);
      setRules(ruleData);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load dashboard data.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function runScraper() {
    setDispatching(true);
    setError(null);
    try {
      await dispatchScraper();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not dispatch scraper.");
    } finally {
      setDispatching(false);
    }
  }

  const matrix = summary?.competitor_matrix ?? [];
  const cheapestBySku = useMemo(() => {
    const result = new Map<string, number>();
    for (const row of matrix) {
      const current = result.get(row.product_id);
      if (current == null || Number(row.current_price) < current) {
        result.set(row.product_id, Number(row.current_price));
      }
    }
    return result;
  }, [matrix]);

  return (
    <main className="min-h-screen">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-4">
          <div>
            <h1 className="text-xl font-semibold text-ink">Competitor Price Intelligence</h1>
            <p className="mt-1 text-sm text-slate-500">Tenant: {summary?.tenant_id ?? "demo"}</p>
          </div>
          <div className="flex items-center gap-2">
            <IconButton title="Refresh" onClick={load}>
              <RefreshCcw className="h-4 w-4" />
            </IconButton>
            <button
              type="button"
              onClick={runScraper}
              disabled={dispatching}
              className="focus-ring inline-flex h-9 items-center gap-2 rounded-md bg-teal px-3 text-sm font-medium text-white hover:bg-teal/90 disabled:opacity-60"
            >
              <Play className="h-4 w-4" />
              {dispatching ? "Running" : "Scrape"}
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-7xl px-5 py-5">
        {error ? (
          <div className="mb-4 rounded-lg border border-rose/30 bg-red-50 px-4 py-3 text-sm text-rose">
            {error}
          </div>
        ) : null}

        <section className="grid gap-3 md:grid-cols-4">
          <KpiCard
            icon={<Activity className="h-4 w-4" />}
            label="Market Position"
            value={summary?.market_position_index == null ? "-" : `${summary.market_position_index}%`}
          />
          <KpiCard
            icon={<Download className="h-4 w-4" />}
            label="Monitored SKUs"
            value={summary?.total_monitored_skus ?? 0}
          />
          <KpiCard
            icon={<Users className="h-4 w-4" />}
            label="Competitors"
            value={summary?.active_competitors ?? 0}
          />
          <KpiCard
            icon={<Bell className="h-4 w-4" />}
            label="48h Alerts"
            value={summary?.price_drop_alerts_48h ?? 0}
          />
        </section>

        <nav className="mt-5 flex flex-wrap gap-1 border-b border-line">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`focus-ring -mb-px h-10 border-b-2 px-3 text-sm font-medium ${
                tab === item.id
                  ? "border-teal text-teal"
                  : "border-transparent text-slate-500 hover:text-ink"
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="py-5">
          {loading ? <Skeleton /> : null}
          {!loading && tab === "overview" ? (
            <Overview matrix={matrix} history={history} rules={rules} targets={targets} />
          ) : null}
          {!loading && tab === "matrix" ? (
            <MatrixTable matrix={matrix} cheapestBySku={cheapestBySku} />
          ) : null}
          {!loading && tab === "trends" ? <Trends history={history} /> : null}
          {!loading && tab === "alerts" ? <Alerts rules={rules} reload={load} /> : null}
          {!loading && tab === "settings" ? <SettingsPanel targets={targets} reload={load} /> : null}
        </div>
      </div>
    </main>
  );
}

function KpiCard({
  icon,
  label,
  value
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
}) {
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between">
        <span className="text-sm text-slate-500">{label}</span>
        <span className="grid h-8 w-8 place-items-center rounded-md bg-mist text-teal">{icon}</span>
      </div>
      <div className="mt-3 text-2xl font-semibold">{value}</div>
    </Card>
  );
}

function Overview({
  matrix,
  history,
  rules,
  targets
}: {
  matrix: MatrixRow[];
  history: HistoryRow[];
  rules: AlertRule[];
  targets: CompetitorTarget[];
}) {
  const latest = history.reduce<string | null>((current, row) => {
    if (!current || new Date(row.scraped_at) > new Date(current)) return row.scraped_at;
    return current;
  }, null);
  return (
    <div className="grid gap-4 lg:grid-cols-[1.4fr_0.8fr]">
      <MatrixTable matrix={matrix.slice(0, 8)} compact />
      <div className="grid gap-4">
        <Card className="p-4">
          <h2 className="text-sm font-semibold">Operations</h2>
          <dl className="mt-4 grid gap-3 text-sm">
            <MetricRow label="Latest scrape" value={dateLabel(latest)} />
            <MetricRow label="Enabled URLs" value={targets.filter((target) => target.enabled).length} />
            <MetricRow label="Alert rules" value={rules.filter((rule) => rule.enabled).length} />
            <MetricRow label="Historical rows" value={history.length} />
          </dl>
        </Card>
        <Card className="p-4">
          <h2 className="text-sm font-semibold">Tenant Controls</h2>
          <div className="mt-4 grid grid-cols-3 gap-2">
            <ControlTile icon={<ShieldCheck className="h-4 w-4" />} label="Roles" />
            <ControlTile icon={<KeyRound className="h-4 w-4" />} label="API Keys" />
            <ControlTile icon={<Settings className="h-4 w-4" />} label="Rules" />
          </div>
        </Card>
      </div>
    </div>
  );
}

function MetricRow({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex items-center justify-between border-b border-line pb-2 last:border-0 last:pb-0">
      <dt className="text-slate-500">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function ControlTile({ icon, label }: { icon: React.ReactNode; label: string }) {
  return (
    <div className="rounded-md border border-line bg-mist p-3 text-center">
      <div className="mx-auto grid h-8 w-8 place-items-center rounded-md bg-white text-teal">{icon}</div>
      <div className="mt-2 text-xs font-medium">{label}</div>
    </div>
  );
}

function MatrixTable({
  matrix,
  cheapestBySku,
  compact = false
}: {
  matrix: MatrixRow[];
  cheapestBySku?: Map<string, number>;
  compact?: boolean;
}) {
  const cheapest =
    cheapestBySku ??
    matrix.reduce((acc, row) => {
      const current = acc.get(row.product_id);
      if (current == null || row.current_price < current) acc.set(row.product_id, row.current_price);
      return acc;
    }, new Map<string, number>());

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <h2 className="text-sm font-semibold">Competitor Matrix</h2>
        <span className="text-xs text-slate-500">{matrix.length} rows</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left text-sm">
          <thead className="bg-mist text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">SKU</th>
              <th className="px-4 py-3">Product</th>
              <th className="px-4 py-3">Competitor</th>
              <th className="px-4 py-3">Price</th>
              <th className="px-4 py-3">Stock</th>
              <th className="px-4 py-3">Scraped</th>
            </tr>
          </thead>
          <tbody>
            {matrix.map((row) => {
              const isCheapest = cheapest.get(row.product_id) === Number(row.current_price);
              return (
                <tr key={`${row.competitor}-${row.product_id}`} className="border-t border-line">
                  <td className="px-4 py-3 font-medium">{row.product_id}</td>
                  <td className="px-4 py-3">{row.product_name}</td>
                  <td className="px-4 py-3">{row.competitor}</td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-md px-2 py-1 font-medium ${
                        isCheapest ? "bg-emerald-50 text-teal" : "bg-red-50 text-rose"
                      }`}
                    >
                      {money(row.current_price, row.currency)}
                    </span>
                  </td>
                  <td className="px-4 py-3">{row.stock_count ?? row.availability}</td>
                  <td className="px-4 py-3 text-slate-500">{dateLabel(row.scraped_at)}</td>
                </tr>
              );
            })}
            {!matrix.length ? (
              <tr>
                <td className="px-4 py-8 text-center text-slate-500" colSpan={6}>
                  No rows
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      {compact ? null : <div className="border-t border-line px-4 py-2 text-xs text-slate-500">Green marks the current lowest price per SKU.</div>}
    </Card>
  );
}

function Trends({ history }: { history: HistoryRow[] }) {
  const series = useMemo(() => {
    const grouped = new Map<string, HistoryRow[]>();
    for (const row of history) {
      const key = `${row.competitor} / ${row.product_id}`;
      grouped.set(key, [...(grouped.get(key) ?? []), row]);
    }
    return Array.from(grouped.entries()).slice(0, 6);
  }, [history]);

  return (
    <Card className="p-4">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-sm font-semibold">30-Day Price Trends</h2>
        <span className="text-xs text-slate-500">{history.length} observations</span>
      </div>
      <div className="h-[420px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart margin={{ top: 8, right: 20, bottom: 8, left: 0 }}>
            <CartesianGrid stroke="#dbe2e7" strokeDasharray="3 3" />
            <XAxis
              dataKey="scraped_at"
              tickFormatter={dateLabel}
              type="category"
              allowDuplicatedCategory={false}
              fontSize={12}
            />
            <YAxis fontSize={12} width={70} />
            <Tooltip labelFormatter={dateLabel} formatter={(value) => money(Number(value))} />
            <Legend />
            {series.map(([name, rows], index) => (
              <Line
                key={name}
                data={rows}
                dataKey="current_price"
                name={name}
                stroke={colors[index % colors.length]}
                strokeWidth={2}
                dot={{ r: 2 }}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}

function Alerts({ rules, reload }: { rules: AlertRule[]; reload: () => Promise<void> }) {
  const [name, setName] = useState("Competitor price cut");
  const [threshold, setThreshold] = useState(-10);
  const [destination, setDestination] = useState("https://example.com/webhook");

  async function submit(event: FormEvent) {
    event.preventDefault();
    await createAlertRule({
      name,
      threshold_pct: threshold,
      channel: "webhook",
      destination,
      enabled: true
    });
    await reload();
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
      <Card className="p-4">
        <h2 className="text-sm font-semibold">Alert Rule</h2>
        <form onSubmit={submit} className="mt-4 grid gap-3">
          <Input label="Name" value={name} onChange={setName} />
          <Input label="Threshold %" type="number" value={String(threshold)} onChange={(value) => setThreshold(Number(value))} />
          <Input label="Webhook" value={destination} onChange={setDestination} />
          <button className="focus-ring inline-flex h-9 items-center justify-center gap-2 rounded-md bg-teal px-3 text-sm font-medium text-white">
            <Bell className="h-4 w-4" />
            Save
          </button>
        </form>
      </Card>
      <Card className="overflow-hidden">
        <div className="border-b border-line px-4 py-3 text-sm font-semibold">Rules</div>
        <div className="divide-y divide-line">
          {rules.map((rule) => (
            <div key={rule.id} className="grid gap-1 px-4 py-3 text-sm md:grid-cols-[1fr_auto]">
              <div>
                <div className="font-medium">{rule.name}</div>
                <div className="text-slate-500">{rule.destination}</div>
              </div>
              <div className="font-medium text-rose">{Number(rule.threshold_pct).toFixed(1)}%</div>
            </div>
          ))}
          {!rules.length ? <div className="px-4 py-8 text-center text-sm text-slate-500">No rules</div> : null}
        </div>
      </Card>
    </div>
  );
}

function SettingsPanel({ targets, reload }: { targets: CompetitorTarget[]; reload: () => Promise<void> }) {
  const [competitor, setCompetitor] = useState("Demo Shop");
  const [url, setUrl] = useState("https://example.com/products");
  const [selectorJson, setSelectorJson] = useState(
    '{ "product_card_selectors": ["[data-product-card]"], "current_price_selectors": ["[data-current-price]"] }'
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    await createCompetitorTarget({
      competitor,
      url,
      selectors: JSON.parse(selectorJson) as Record<string, unknown>,
      enabled: true
    });
    await reload();
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
      <Card className="p-4">
        <h2 className="text-sm font-semibold">Competitor URL</h2>
        <form onSubmit={submit} className="mt-4 grid gap-3">
          <Input label="Competitor" value={competitor} onChange={setCompetitor} />
          <Input label="URL" value={url} onChange={setUrl} />
          <label className="grid gap-1 text-sm">
            <span className="font-medium">Selectors</span>
            <textarea
              value={selectorJson}
              onChange={(event) => setSelectorJson(event.target.value)}
              className="focus-ring min-h-32 rounded-md border border-line bg-white px-3 py-2 font-mono text-xs"
            />
          </label>
          <button className="focus-ring inline-flex h-9 items-center justify-center gap-2 rounded-md bg-teal px-3 text-sm font-medium text-white">
            <LinkIcon className="h-4 w-4" />
            Save
          </button>
        </form>
      </Card>
      <Card className="overflow-hidden">
        <div className="border-b border-line px-4 py-3 text-sm font-semibold">Targets</div>
        <div className="divide-y divide-line">
          {targets.map((target) => (
            <div key={target.id} className="grid gap-1 px-4 py-3 text-sm">
              <div className="flex items-center justify-between gap-3">
                <span className="font-medium">{target.competitor}</span>
                <span className={`text-xs ${target.enabled ? "text-teal" : "text-slate-500"}`}>
                  {target.enabled ? "Enabled" : "Paused"}
                </span>
              </div>
              <div className="truncate text-slate-500">{target.url}</div>
            </div>
          ))}
          {!targets.length ? <div className="px-4 py-8 text-center text-sm text-slate-500">No targets</div> : null}
        </div>
      </Card>
    </div>
  );
}

function Input({
  label,
  value,
  onChange,
  type = "text"
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
}) {
  return (
    <label className="grid gap-1 text-sm">
      <span className="font-medium">{label}</span>
      <input
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="focus-ring h-9 rounded-md border border-line bg-white px-3"
      />
    </label>
  );
}

function Skeleton() {
  return (
    <Card className="p-8 text-center text-sm text-slate-500">
      Loading dashboard
    </Card>
  );
}
