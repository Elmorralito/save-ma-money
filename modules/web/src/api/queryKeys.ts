/**
 * Hierarchical TanStack Query key factory (PPT-048).
 *
 * Keep keys stable and serializable. Feature screens (#117+) extend this factory —
 * do not invent ad-hoc string keys in components.
 */
export const queryKeys = {
  all: ["papita"] as const,
  auth: {
    all: ["papita", "auth"] as const,
    session: () => ["papita", "auth", "session"] as const,
  },
  meta: {
    all: ["papita", "meta"] as const,
    clientContract: () => ["papita", "meta", "client-contract"] as const,
  },
  health: {
    all: ["papita", "health"] as const,
    root: () => ["papita", "health", "root"] as const,
    live: () => ["papita", "health", "live"] as const,
  },
  accounts: {
    all: ["papita", "accounts"] as const,
    lists: () => ["papita", "accounts", "list"] as const,
    list: (filters: Record<string, string | number | boolean | undefined>) =>
      ["papita", "accounts", "list", filters] as const,
    details: () => ["papita", "accounts", "detail"] as const,
    detail: (accountId: string) => ["papita", "accounts", "detail", accountId] as const,
  },
  categories: {
    all: ["papita", "categories"] as const,
    lists: () => ["papita", "categories", "list"] as const,
    list: (filters: Record<string, string | number | boolean | undefined>) =>
      ["papita", "categories", "list", filters] as const,
    details: () => ["papita", "categories", "detail"] as const,
    detail: (categoryId: string) => ["papita", "categories", "detail", categoryId] as const,
  },
  transactions: {
    all: ["papita", "transactions"] as const,
    lists: () => ["papita", "transactions", "list"] as const,
    list: (filters: Record<string, string | number | boolean | undefined>) =>
      ["papita", "transactions", "list", filters] as const,
    details: () => ["papita", "transactions", "detail"] as const,
    detail: (transactionId: string) => ["papita", "transactions", "detail", transactionId] as const,
  },
  reports: {
    all: ["papita", "reports"] as const,
    spending: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "reports", "spending", filters] as const,
    operatingCashflow: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "reports", "operatingCashflow", filters] as const,
    plannedVsActual: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "reports", "plannedVsActual", filters] as const,
    debtPaydown: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "reports", "debtPaydown", filters] as const,
    financialHealth: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "reports", "financialHealth", filters] as const,
  },
  ingestion: {
    all: ["papita", "ingestion"] as const,
    latestRun: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "ingestion", "latestRun", filters] as const,
    gmailStatus: () => ["papita", "ingestion", "gmailStatus"] as const,
    runs: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "ingestion", "runs", filters] as const,
    connections: (filters: Record<string, string | number | boolean | undefined | null>) =>
      ["papita", "ingestion", "connections", filters] as const,
  },
  transactionTemplates: {
    all: ["papita", "transactionTemplates"] as const,
    lists: () => ["papita", "transactionTemplates", "list"] as const,
    list: (filters: Record<string, string | number | boolean | undefined>) =>
      ["papita", "transactionTemplates", "list", filters] as const,
    details: () => ["papita", "transactionTemplates", "detail"] as const,
    detail: (templateId: string) =>
      ["papita", "transactionTemplates", "detail", templateId] as const,
    upcomingDuesAll: () => ["papita", "transactionTemplates", "upcomingDues"] as const,
    upcomingDues: (filters: Record<string, string | number | boolean | undefined>) =>
      ["papita", "transactionTemplates", "upcomingDues", filters] as const,
  },
} as const;
