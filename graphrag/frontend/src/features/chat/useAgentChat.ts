import { useCallback, useRef, useState } from "react";
import {
  askAgent,
  type AgentEvent,
  type HistoryTurn,
  type PersonGraph,
  type Source,
  type Usage,
} from "../../lib/agentApi";

export interface ToolCall {
  id: string;
  name: string;
  input: Record<string, unknown>;
  result?: { ok: boolean; ms: number; queries?: number | null; data?: unknown; text?: string };
}

export interface Step {
  n: number;
  thinking: string;
  text: string;
  tools: ToolCall[];
  firstTextAt?: number; // client clock, first streamed text of this step
}

export interface Message {
  id: number;
  sender: "user" | "bot";
  text: string;
  // bot only
  steps?: Step[];
  sources?: Source[];
  graph?: PersonGraph;
  status?: "running" | "done" | "error";
  meta?: {
    model?: string;
    usage?: Usage;
    elapsedMs?: number; // server-measured, on success
    steps?: number;
    grounded?: boolean;
    startedAt?: number; // client clock, for the session metrics
    clientMs?: number; // wall time seen by the browser, whatever the outcome
    cancelled?: boolean;
    sparqlQueries?: number;
    firstAnswerMs?: number; // question sent -> first word of the answer on screen
  };
}

const TOOL_STATUS: Record<string, string> = {
  search_entities: "Identification des personnes et des lieux…",
  search_registers: "Recherche dans les registres…",
  get_sessions: "Consultation des séances…",
  find_mentions: "Recherche des mentions…",
  get_objet: "Lecture des procès-verbaux…",
  describe_entity: "Consultation des fiches…",
  get_graph_schema: "Préparation d'une requête…",
  sparql_query: "Interrogation structurée des registres…",
};

/** What the bot bubble shows while the agent works. */
export function liveStatus(message: Message): string {
  const last = message.steps?.at(-1);
  const pending = last?.tools.find((t) => !t.result);
  if (pending) return TOOL_STATUS[pending.name] ?? "Recherche…";
  if (last?.tools.length) return "Analyse des documents…";
  return "L'historien prépare son enquête…";
}

function applyEvent(message: Message, event: AgentEvent): Message {
  const steps = [...(message.steps ?? [])];
  const stepOf = (n: number): Step => {
    let i = steps.findIndex((s) => s.n === n);
    if (i < 0) {
      steps.push({ n, thinking: "", text: "", tools: [] });
      i = steps.length - 1;
    } else {
      steps[i] = { ...steps[i], tools: [...steps[i].tools] };
    }
    return steps[i];
  };

  switch (event.type) {
    case "start":
      return { ...message, meta: { ...message.meta, model: event.model } };
    case "thinking":
      stepOf(event.step).thinking += event.text;
      return { ...message, steps };
    case "text": {
      const s = stepOf(event.step);
      s.firstTextAt ??= Date.now();
      s.text += event.text;
      return { ...message, steps };
    }
    case "step_reset": {
      const s = stepOf(event.step);
      s.thinking = "";
      s.text = "";
      s.firstTextAt = undefined;
      return { ...message, steps };
    }
    case "tool_call":
      stepOf(event.step).tools.push({ id: event.id, name: event.name, input: event.input });
      return { ...message, steps };
    case "tool_result": {
      const s = stepOf(event.step);
      s.tools = s.tools.map((t) =>
        t.id === event.id ? { ...t, result: { ok: event.ok, ms: event.ms, queries: event.queries, data: event.data, text: event.text } } : t,
      );
      return { ...message, steps };
    }
    case "final": {
      // The answer is the text of the last step (the one without tool calls).
      const answerStep = steps.at(-1);
      const started = message.meta?.startedAt;
      const firstAnswerMs =
        answerStep?.firstTextAt && started && answerStep.tools.length === 0 ? answerStep.firstTextAt - started : undefined;
      return {
        ...message,
        text: event.answer,
        sources: event.sources,
        status: "done",
        meta: {
          ...message.meta,
          usage: event.usage,
          elapsedMs: event.elapsed_ms,
          steps: event.steps,
          grounded: event.grounded,
          sparqlQueries: event.sparql_queries,
          firstAnswerMs,
        },
      };
    }
    case "graph":
      return { ...message, graph: { persons: event.persons, nodes: event.nodes, edges: event.edges } };
    case "error":
      return { ...message, text: event.message, status: "error" };
  }
}

/** The text of the step being written, once the agent has stopped calling tools. */
export function streamingAnswer(message: Message): string {
  const last = message.steps?.at(-1);
  if (!last || last.tools.length > 0) return "";
  // Hide the trailing <sources_utilisees> tag, even half-streamed (the final answer arrives already stripped).
  // Answers are plain text, so the first "<" starts the tag.
  const cut = last.text.indexOf("<");
  return cut < 0 ? last.text : last.text.slice(0, cut).trimEnd();
}

export function useAgentChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);

  const ask = useCallback(
    async (question: string) => {
      if (busy || !question.trim()) return;
      // Only answered questions: a question whose answer failed or was cancelled is left out with it.
      const history: HistoryTurn[] = messages
        .filter((m, i) => (m.sender === "user" ? messages[i + 1]?.status === "done" : m.status === "done"))
        .map((m) =>
          m.sender === "user"
            ? { role: "user", content: m.text }
            : {
                role: "assistant",
                content: m.text,
                sources: (m.sources ?? []).slice(0, 20).map(({ objet, cite_as, date }) => ({ objet, cite_as, date })),
              },
        );
      const botId = Date.now() + 1;
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), sender: "user", text: question },
        { id: botId, sender: "bot", text: "", steps: [], status: "running", meta: { startedAt: Date.now() } },
      ]);
      setBusy(true);
      abort.current = new AbortController();
      const update = (fn: (m: Message) => Message) =>
        setMessages((prev) => prev.map((m) => (m.id === botId ? fn(m) : m)));
      const finish = (extra: Partial<NonNullable<Message["meta"]>> = {}) =>
        update((m) => ({
          ...m,
          meta: { ...m.meta, clientMs: Date.now() - (m.meta?.startedAt ?? Date.now()), ...extra },
        }));
      try {
        await askAgent(question, history, (event) => update((m) => applyEvent(m, event)), abort.current.signal);
        update((m) => (m.status === "running" ? { ...m, status: "error", text: "La réponse a été interrompue." } : m));
        finish();
      } catch (error) {
        const aborted = error instanceof DOMException && error.name === "AbortError";
        const text = aborted
          ? "Question annulée."
          : `Désolé, l'historien a rencontré un problème technique : ${(error as Error).message}`;
        update((m) => ({ ...m, status: "error", text }));
        finish({ cancelled: aborted });
      } finally {
        setBusy(false);
        abort.current = null;
      }
    },
    [busy, messages],
  );

  const stop = useCallback(() => abort.current?.abort(), []);
  const reset = useCallback(() => {
    abort.current?.abort();
    setMessages([]);
  }, []);

  return { messages, busy, ask, stop, reset };
}
