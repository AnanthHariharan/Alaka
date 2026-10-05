// Shapes returned by the Alaka API (see alaka/api/*.py). All money fields are integer cents.

export type AccountClass = "cash" | "investment" | "retirement" | "hsa" | "credit";

export interface ReviewCount { needs_review: number; flagged: number; total: number }

export interface Overview {
  as_of: string;
  net_worth: { total: number; by_class: Record<AccountClass, number>; missing: string[]; stale_manual: string[] };
  month: {
    label: string; gross: number; net: number; net_of_reimbursements: number; income: number; cash_flow: number;
    unresolved: { count: number; spending_cents: number };
  };
  budget: { total_budget: number; spent_in_budgeted: number; days_elapsed: number; days_in_month: number };
  review: ReviewCount;
  last_sync: { status: string; finished_at: string | null; trigger: string } | null;
  connections_needing_attention: { institution: string; status: string }[];
}

export interface CategoryAmounts { gross: number; refunds: number; net: number; reimbursed: number; net_of_reimbursed: number }
export interface MonthSummary {
  month: string; gross: number; refunds: number; net: number; income: number; reimbursements: number;
  reimbursements_unallocated: number; net_of_reimbursements: number;
  by_category: Record<string, CategoryAmounts>;
  unresolved: { count: number; spending_cents: number };
}

export interface CashflowRow { month: string; income: number; reimbursements: number; spending: number; net: number; unresolved_count: number }

export interface AccountRow {
  id: number; name: string; mask: string | null; class: AccountClass; manual: boolean; institution: string;
  item_id: number | null; status: string; last_synced_at: string | null; balance_cents: number | null; as_of: string | null; stale: boolean;
}
export interface NetWorth { total: number; by_class: Record<AccountClass, number>; accounts: AccountRow[]; missing: string[]; stale_manual: string[] }
export interface NetWorthPoint { date: string; by_class: Record<AccountClass, number | null>; total: number; complete: boolean }

export interface Subscription {
  merchant: string; cadence: "weekly" | "monthly" | "yearly"; charges: number; last_amount_cents: number; monthly_cents: number;
  yearly_cents: number; first_charge: string; last_charge: string; next_expected: string; active: boolean; jev_confirmed: boolean;
  category: string | null; account: string;
}
export interface Subscriptions { subscriptions: Subscription[]; active_monthly_cents: number; active_yearly_cents: number }

export interface UnusualTx {
  id: number; date: string; merchant: string; amount_cents: number; score: number; category: string | null; account: string;
  typical_cents: number | null; times_seen: number;
}

export interface BudgetRow {
  category: string; budget: number | null; spent: number; remaining: number | null; pct: number | null; projected: number;
  over: boolean; projected_over: boolean;
}
export interface BudgetStatus {
  month: string; rows: BudgetRow[]; total_budget: number; spent_in_budgeted: number; spent_total: number; unattributed: number;
  days_elapsed: number; days_in_month: number; unresolved: { count: number; spending_cents: number };
}

export interface DrillTx {
  id: number; date: string; merchant: string; amount_cents: number; flow_type: string; category: string | null;
  account: string; status: string; unusualness: number | null;
}

export interface ReviewOptions { flow_types: string[]; categories: string[] }
export interface Suggestion {
  flow_type: string; category: string | null; flow_type_conf: number | null; category_conf: number | null;
  tags: Record<string, unknown>; source: string; status: string; reason: string | null;
}
export interface ReviewItem {
  id: number; date: string; merchant: string; description: string; amount_cents: number; amount: string; account: string;
  plaid_category: string | null; suggestion: Suggestion; always_ask_merchant: boolean;
}

export interface Acc { n: number; correct: number; accuracy: number | null }
export interface Accuracy {
  labeled: number; labeled_by: string; note: string;
  jev_layer1: Record<string, Acc>; jev_layer2: Record<string, Acc>;
  plaid_baseline: Record<string, Acc>;
  handling_over_time: { month: string; rule: number; jev: number; ananth: number; assistant: number }[];
}

export interface SyncRun { id: number; trigger: string; started_at: string; finished_at: string | null; status: string }
