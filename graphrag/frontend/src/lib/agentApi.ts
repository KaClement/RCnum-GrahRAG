// Client for the agent API: POST /api/ask streams NDJSON events (see src/rcnum_graphrag/agent/loop.py).
import type { Key, Lang } from "../i18n";

export interface Source {
  objet: string;
  date: string | null;
  folio: string | null;
  cite_as: string | null;
  heading: string | null;
  cited: boolean;
}

export interface Usage {
  input_tokens?: number;
  output_tokens?: number;
  cache_read_input_tokens?: number;
  cache_creation_input_tokens?: number;
}

export interface GraphNode {
  id: string;
  label: string;
  kind: "person" | "surname" | "group" | "objet";
  centre: boolean;
  properties: Record<string, string | string[] | null>;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
  ambiguous: boolean;
  confidence?: number;
}

export interface PersonGraph {
  persons: string[];
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export type AgentEvent =
  | { type: "start"; model: string }
  | { type: "thinking"; step: number; text: string }
  | { type: "text"; step: number; text: string }
  | { type: "step_reset"; step: number }
  | { type: "tool_call"; step: number; id: string; name: string; input: Record<string, unknown> }
  | {
      type: "tool_result";
      step: number;
      id: string;
      name: string;
      ok: boolean;
      ms: number;
      queries?: number | null; // SPARQL queries this call sent to the knowledge graph
      data?: unknown;
      text?: string;
    }
  | {
      type: "final";
      answer: string;
      sources: Source[];
      steps: number;
      stop_reason: string | null;
      grounded: boolean; // false when no data was read from the graph for this answer
      usage: Usage;
      elapsed_ms: number;
      sparql_queries?: number; // all SPARQL queries for this answer, person graph included
      cached?: boolean; // replayed from the answer cache
    }
  | ({ type: "graph" } & PersonGraph)
  | { type: "error"; message: string };

export interface HistoryTurn {
  role: "user" | "assistant";
  content: string;
  // sources of an earlier answer, so the model knows it was researched
  sources?: { objet: string; cite_as: string | null; date: string | null }[];
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

export async function askAgent(
  question: string,
  history: HistoryTurn[],
  language: Lang, // language of the answer (and of the server's error messages)
  onEvent: (event: AgentEvent) => void,
  t: (key: Key, vars?: Record<string, string | number>) => string,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}/api/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history, language }),
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const fallback = response.status === 429 ? t("error.tooMany") : t("error.http", { status: response.status });
    throw new Error(typeof body.detail === "string" ? body.detail : fallback);
  }
  if (!response.body) throw new Error(t("error.noStream"));

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = done ? "" : (lines.pop() ?? "");
    for (const line of lines) {
      if (!line.trim()) continue;
      try {
        onEvent(JSON.parse(line) as AgentEvent);
      } catch {
        console.error("Ligne illisible dans le flux de l'agent :", line);
      }
    }
    if (done) break;
  }
}
