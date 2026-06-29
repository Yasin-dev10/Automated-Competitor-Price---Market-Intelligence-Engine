export type MatrixRow = {
  tenant_id?: string;
  competitor: string;
  product_id: string;
  product_name: string;
  current_price: number;
  original_price?: number | null;
  currency: string;
  availability: string;
  stock_count?: number | null;
  scraped_at: string;
};

export type HistoryRow = MatrixRow & {
  current_price_usd?: number | null;
  normalized_unit_price_usd?: number | null;
};

export type DashboardSummary = {
  tenant_id: string;
  market_position_index: number | null;
  total_monitored_skus: number;
  active_competitors: number;
  price_drop_alerts_48h: number;
  latest_scrape: string | null;
  competitor_matrix: MatrixRow[];
};

export type CompetitorTarget = {
  id: string;
  competitor: string;
  url: string;
  selectors: Record<string, unknown>;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type AlertRule = {
  id: string;
  name: string;
  competitor?: string | null;
  product_id?: string | null;
  threshold_pct: number;
  channel: string;
  destination: string;
  enabled: boolean;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
const DEMO_TENANT_ID =
  process.env.NEXT_PUBLIC_DEMO_TENANT_ID ?? "00000000-0000-0000-0000-000000000001";

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Tenant-ID": DEMO_TENANT_ID,
      "X-Tenant-Role": "admin",
      ...(init.headers ?? {})
    },
    cache: "no-store"
  });
  if (!response.ok) {
    throw new Error(await response.text());
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

export function getDashboardSummary() {
  return apiFetch<DashboardSummary>("/api/v1/dashboard/summary");
}

export function getPriceHistory(days = 30) {
  return apiFetch<{ tenant_id: string; data: HistoryRow[] }>(
    `/api/v1/analytics/price-history?days=${days}`
  );
}

export function getCompetitorTargets() {
  return apiFetch<CompetitorTarget[]>("/api/v1/competitors/urls");
}

export function createCompetitorTarget(payload: {
  competitor: string;
  url: string;
  selectors: Record<string, unknown>;
  enabled: boolean;
}) {
  return apiFetch<CompetitorTarget>("/api/v1/competitors/urls", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function getAlertRules() {
  return apiFetch<AlertRule[]>("/api/v1/alerts/rules");
}

export function createAlertRule(payload: {
  name: string;
  competitor?: string;
  product_id?: string;
  threshold_pct: number;
  channel: string;
  destination: string;
  enabled: boolean;
}) {
  return apiFetch<AlertRule>("/api/v1/alerts/rules", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function dispatchScraper() {
  return apiFetch<{ status: string; target_count: number }>("/api/v1/scraper/dispatch", {
    method: "POST",
    body: JSON.stringify({})
  });
}
