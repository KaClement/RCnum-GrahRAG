import { useState } from "react";
import styles from "../../pages/Chat.module.css";
import type { Step, ToolCall } from "./useAgentChat";

const TOOL_LABELS: Record<string, string> = {
  search_entities: "Identification des entités",
  search_registers: "Recherche dans les registres",
  get_sessions: "Séances",
  find_mentions: "Mentions d'une entité",
  get_objet: "Lecture d'un objet",
  describe_entity: "Fiche d'une entité",
  get_graph_schema: "Schéma du graphe",
  sparql_query: "Requête SPARQL",
};

function SparqlRows({ data }: { data: { columns?: string[]; rows?: Record<string, string>[] } }) {
  const columns = data.columns ?? [];
  const rows = data.rows ?? [];
  if (!rows.length) {
    return <div className={styles.sparqlResultCombined}>Aucun résultat.</div>;
  }
  return (
    <div className={styles.tableContainer}>
      <table className={styles.sparqlTable}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c} title={row[c]}>
                  {row[c] ?? ""}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ToolCard({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(false);
  const { result } = call;
  const isSparql = call.name === "sparql_query" && typeof call.input.query === "string";
  const args = isSparql ? { ...call.input, query: undefined } : call.input;
  const argsText = JSON.stringify(args, (_, v) => (v === undefined ? undefined : v));

  return (
    <div className={styles.toolCard}>
      <div className={styles.ragCardHeader}>
        <span className={styles.ragCardLabel}>{TOOL_LABELS[call.name] ?? call.name}</span>
        {result ? (
          <span className={result.ok ? styles.simHigh : styles.simLow}>
            {result.ok ? `${result.ms} ms` : "erreur"}
          </span>
        ) : (
          <span className={styles.pending}>en cours…</span>
        )}
      </div>
      {isSparql && <pre className={styles.sparqlQuery}>{String(call.input.query)}</pre>}
      {argsText !== "{}" && <code className={styles.toolArgs}>{argsText}</code>}
      {result && isSparql && result.ok && result.data !== undefined && (
        <SparqlRows data={result.data as { columns?: string[]; rows?: Record<string, string>[] }} />
      )}
      {result && !(isSparql && result.ok) && (
        <>
          <button className={styles.expandBtn} onClick={() => setOpen(!open)}>
            {open ? "Masquer le résultat" : "Voir le résultat"}
          </button>
          {open && (
            <pre className={styles.sparqlResult}>
              {result.data !== undefined ? JSON.stringify(result.data, null, 2) : result.text}
            </pre>
          )}
        </>
      )}
    </div>
  );
}

export default function TraceStep({ step, isFinal }: { step: Step; isFinal: boolean }) {
  const [showThinking, setShowThinking] = useState(false);
  return (
    <div className={styles.traceCard}>
      <h4 className={styles.agentName}>
        Étape {step.n}
        {isFinal ? " · rédaction" : ""}
      </h4>
      {step.thinking && (
        <div className="mb-2">
          <button className={styles.expandBtn} onClick={() => setShowThinking(!showThinking)}>
            {showThinking ? "Masquer le raisonnement" : "Voir le raisonnement"}
          </button>
          {showThinking && <p className={`${styles.plainAgentText} mt-2`}>{step.thinking}</p>}
        </div>
      )}
      {step.text && !isFinal && <p className={`${styles.plainAgentText} mb-2`}>{step.text}</p>}
      {step.tools.length > 0 && (
        <div className={styles.toolList}>
          {step.tools.map((call) => (
            <ToolCard key={call.id} call={call} />
          ))}
        </div>
      )}
    </div>
  );
}
