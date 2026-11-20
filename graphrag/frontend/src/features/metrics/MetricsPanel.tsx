import { useState } from "react";
import type { Message } from "../chat/useAgentChat";
import styles from "./MetricsPanel.module.css";

// Service objectives for this session. Client-side only: they describe what this browser saw.
const SLA = {
  latencyMs: 30_000, // an answer should arrive within 30 s…
  latencyShare: 0.95, // …for 95 % of the questions
  successRate: 0.95,
  groundedRate: 0.9,
};

interface Row {
  id: number;
  question: string;
  status: "running" | "done" | "error" | "cancelled";
  ms?: number;
  firstWordMs?: number; // time to the first word of the answer on screen
  tokens: number;
  steps?: number;
  grounded?: boolean;
  tools: Record<string, { calls: number; queries: number }>; // per tool name
  calls: number; // tool calls made by the agent
  queries: number; // SPARQL queries sent to the knowledge graph for this answer
  toolErrors: number;
}

// Queries made after the answer to draw the person graph (not tool calls of the agent).
const PERSON_GRAPH = "__person_graph";

// Plain-language names for the MCP tools (each one queries the knowledge graph).
const TOOL_LABEL: Record<string, string> = {
  sparql_query: "Requête SPARQL",
  search_registers: "Recherche plein texte",
  search_entities: "Recherche d'entités",
  get_objet: "Lecture d'objet",
  get_sessions: "Séances par date",
  find_mentions: "Mentions d'entité",
  describe_entity: "Fiche d'entité",
  get_graph_schema: "Schéma du graphe",
  get_person_graph: "Graphe de personnes",
  find_persons_in_text: "Personnes dans un texte",
  [PERSON_GRAPH]: "Graphe affiché",
};

function percentile(sorted: number[], p: number): number | undefined {
  if (!sorted.length) return undefined;
  return sorted[Math.min(sorted.length - 1, Math.ceil(p * sorted.length) - 1)];
}

const fmtS = (ms?: number) => (ms === undefined ? "—" : `${(ms / 1000).toFixed(1)} s`);
const fmtN = (n: number) => n.toLocaleString("fr-CH");
const fmtPct = (x?: number) => (x === undefined ? "—" : `${Math.round(x * 100)} %`);

function rowsOf(messages: Message[]): Row[] {
  const rows: Row[] = [];
  messages.forEach((m, i) => {
    if (m.sender !== "bot") return;
    const u = m.meta?.usage ?? {};
    const calls = (m.steps ?? []).flatMap((s) => s.tools);
    const tools: Row["tools"] = {};
    for (const t of calls) {
      const entry = (tools[t.name] ??= { calls: 0, queries: 0 });
      entry.calls += 1;
      entry.queries += t.result?.queries ?? 0;
    }
    const fromTools = Object.values(tools).reduce((n, t) => n + t.queries, 0);
    // The final total also counts the queries of the person graph drawn under the answer.
    const total = m.meta?.sparqlQueries ?? fromTools;
    if (total > fromTools) tools[PERSON_GRAPH] = { calls: 0, queries: total - fromTools };
    rows.push({
      id: m.id,
      question: messages[i - 1]?.text ?? "",
      status: m.meta?.cancelled ? "cancelled" : (m.status ?? "running"),
      ms: m.meta?.elapsedMs ?? m.meta?.clientMs,
      firstWordMs: m.meta?.firstAnswerMs,
      tokens:
        (u.input_tokens ?? 0) + (u.output_tokens ?? 0) + (u.cache_read_input_tokens ?? 0) + (u.cache_creation_input_tokens ?? 0),
      steps: m.meta?.steps,
      grounded: m.meta?.grounded,
      tools,
      calls: calls.length,
      queries: total,
      toolErrors: calls.filter((t) => t.result && !t.result.ok).length,
    });
  });
  return rows;
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className={styles.tile}>
      <span className={styles.tileLabel}>{label}</span>
      <span className={styles.tileValue}>{value}</span>
      {sub && <span className={styles.tileSub}>{sub}</span>}
    </div>
  );
}

function SlaRow({ label, target, actual }: { label: string; target: number; actual?: number }) {
  const state = actual === undefined ? "none" : actual >= target ? "ok" : actual >= target - 0.1 ? "warn" : "bad";
  const icon = { none: "–", ok: "✓", warn: "!", bad: "✕" }[state];
  const word = { none: "Pas de données", ok: "Respecté", warn: "Proche", bad: "Non respecté" }[state];
  return (
    <div className={styles.sla}>
      <div className={styles.slaHead}>
        <span className={styles.slaLabel}>{label}</span>
        <span className={`${styles.badge} ${styles[`badge_${state}`]}`}>
          <span aria-hidden>{icon}</span> {word}
        </span>
      </div>
      <div className={styles.meter} role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((actual ?? 0) * 100)} aria-label={label}>
        <div className={`${styles.meterFill} ${styles[`fill_${state}`]}`} style={{ width: `${(actual ?? 0) * 100}%` }} />
        <div className={styles.meterTarget} style={{ left: `${target * 100}%` }} title={`Objectif ${fmtPct(target)}`} />
      </div>
      <div className={styles.slaFoot}>
        <span>{fmtPct(actual)}</span>
        <span>objectif {fmtPct(target)}</span>
      </div>
    </div>
  );
}

function LatencyChart({ rows }: { rows: Row[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const data = rows.filter((r) => r.ms !== undefined && r.status !== "running").slice(-24);
  if (!data.length) return <p className={styles.empty}>Les latences apparaîtront après la première réponse.</p>;

  const W = 320;
  const H = 120;
  const top = 8;
  const max = Math.max(SLA.latencyMs * 1.2, ...data.map((r) => r.ms!));
  const y = (ms: number) => H - (ms / max) * (H - top);
  const slot = W / Math.max(data.length, 8);
  const bw = Math.min(22, slot - 2);
  const h = hover !== null ? data[hover] : null;

  return (
    <div className={styles.chartWrap}>
      <svg viewBox={`0 0 ${W} ${H + 1}`} className={styles.chart} role="img" aria-label="Latence par question" onMouseLeave={() => setHover(null)}>
        {[0.5, 1].map((f) => (
          <line key={f} x1={0} x2={W} y1={y(max * f)} y2={y(max * f)} className={styles.grid} />
        ))}
        <line x1={0} x2={W} y1={H} y2={H} className={styles.axis} />
        {data.map((r, i) => {
          const x = i * slot + (slot - bw) / 2;
          const bh = Math.max(2, H - y(r.ms!));
          const breach = r.ms! > SLA.latencyMs || r.status === "error";
          return (
            <g key={r.id} onMouseEnter={() => setHover(i)}>
              <rect x={i * slot} y={0} width={slot} height={H} fill="transparent" />
              <path
                d={`M${x},${H} v${-(bh - 4)} a4,4 0 0 1 4,-4 h${bw - 8} a4,4 0 0 1 4,4 v${bh - 4} z`}
                className={`${styles.bar} ${breach ? styles.barBreach : ""} ${hover === i ? styles.barHover : ""}`}
              />
            </g>
          );
        })}
        <line x1={0} x2={W} y1={y(SLA.latencyMs)} y2={y(SLA.latencyMs)} className={styles.slaLine} />
        <text x={W - 2} y={y(SLA.latencyMs) - 4} textAnchor="end" className={styles.slaText}>
          SLA {SLA.latencyMs / 1000} s
        </text>
      </svg>
      <div className={styles.chartTip} aria-live="polite">
        {h ? (
          <>
            <strong>{fmtS(h.ms)}</strong> · {h.question.length > 48 ? `${h.question.slice(0, 48)}…` : h.question}
          </>
        ) : (
          <span className={styles.muted}>Survolez une barre pour le détail</span>
        )}
      </div>
    </div>
  );
}

function ToolBreakdown({ row }: { row?: Row }) {
  if (!row) return <p className={styles.empty}>Le détail apparaîtra après la première question.</p>;
  const entries = Object.entries(row.tools).sort(
    (a, b) => b[1].queries - a[1].queries || b[1].calls - a[1].calls || a[0].localeCompare(b[0]),
  );
  const max = Math.max(1, ...entries.map(([, t]) => t.queries));
  const plural = (n: number) => (n > 1 ? "s" : "");
  return (
    <>
      <p className={styles.forQuestion} title={row.question}>
        « {row.question.length > 70 ? `${row.question.slice(0, 70)}…` : row.question} »
      </p>
      <div className={styles.toolStats}>
        <div>
          <span className={styles.toolStatValue}>{row.queries}</span>
          <span className={styles.toolStatLabel}>requête{plural(row.queries)} SPARQL</span>
        </div>
        <div>
          <span className={styles.toolStatValue}>{row.calls}</span>
          <span className={styles.toolStatLabel}>appel{plural(row.calls)} d'outils</span>
        </div>
        <div>
          <span className={styles.toolStatValue}>{row.steps ?? "—"}</span>
          <span className={styles.toolStatLabel}>étape{plural(row.steps ?? 0)}</span>
        </div>
      </div>
      {entries.length === 0 ? (
        <p className={styles.empty}>{row.status === "running" ? "En cours…" : "Aucune requête au graphe pour cette réponse."}</p>
      ) : (
        <>
          <div className={styles.toolHead}>
            <span>Outil</span>
            <span>Requêtes SPARQL</span>
          </div>
          <ul className={styles.toolBars}>
            {entries.map(([name, t]) => (
              <li key={name} title={name === PERSON_GRAPH ? "Requêtes faites après la réponse pour dessiner le graphe" : name}>
                <span className={styles.toolName}>
                  {TOOL_LABEL[name] ?? name}
                  {t.calls > 1 && <span className={styles.toolCalls}> ×{t.calls}</span>}
                </span>
                <span className={styles.toolTrack}>
                  <span
                    className={`${styles.toolFill} ${name === "sparql_query" ? styles.toolFillSparql : ""}`}
                    style={{ width: `${(t.queries / max) * 100}%` }}
                  />
                </span>
                <span className={styles.toolCount}>{t.queries}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {row.toolErrors > 0 && (
        <p className={styles.caption}>
          {row.toolErrors} appel{plural(row.toolErrors)} en erreur (relancé{plural(row.toolErrors)} par l'agent)
        </p>
      )}
    </>
  );
}

const STATUS_LABEL: Record<Row["status"], string> = {
  running: "En cours",
  done: "Réussie",
  error: "Échec",
  cancelled: "Annulée",
};

export default function MetricsPanel({ messages, onClose }: { messages: Message[]; onClose: () => void }) {
  const rows = rowsOf(messages);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selected = rows.find((r) => r.id === selectedId) ?? rows.at(-1);
  const totalSparql = rows.reduce((n, r) => n + r.queries, 0);
  const totalCalls = rows.reduce((n, r) => n + r.calls, 0);
  const finished = rows.filter((r) => r.status !== "running" && r.status !== "cancelled");
  const done = finished.filter((r) => r.status === "done");
  const running = rows.some((r) => r.status === "running");
  const lat = done.map((r) => r.ms!).filter((x) => x !== undefined).sort((a, b) => a - b);
  const firstWord = done
    .map((r) => r.firstWordMs)
    .filter((x): x is number => x !== undefined)
    .sort((a, b) => a - b);

  const usage = messages.reduce(
    (acc, m) => {
      const u = m.meta?.usage;
      if (!u) return acc;
      acc.input += u.input_tokens ?? 0;
      acc.output += u.output_tokens ?? 0;
      acc.cacheRead += u.cache_read_input_tokens ?? 0;
      acc.cacheWrite += u.cache_creation_input_tokens ?? 0;
      return acc;
    },
    { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  );
  const totalIn = usage.input + usage.cacheRead + usage.cacheWrite;
  const totalTokens = totalIn + usage.output;
  const cacheShare = totalIn ? usage.cacheRead / totalIn : undefined;
  const model = [...messages].reverse().find((m) => m.meta?.model)?.meta?.model;

  const successRate = finished.length ? done.length / finished.length : undefined;
  const latencyOk = finished.length ? finished.filter((r) => r.status === "done" && r.ms! <= SLA.latencyMs).length / finished.length : undefined;
  const groundedRate = done.length ? done.filter((r) => r.grounded !== false).length / done.length : undefined;

  return (
    <aside className={styles.panel} aria-label="Métriques de la session">
      <header className={styles.header}>
        <div>
          <h3 className={styles.title}>Métriques</h3>
          <p className={styles.subtitle}>
            {running && <span className={styles.liveDot} aria-hidden />}
            {running ? "Question en cours · " : ""}Session en cours{model ? ` · ${model}` : ""}
          </p>
        </div>
        <button className={styles.close} onClick={onClose} aria-label="Fermer">
          <svg viewBox="0 0 24 24" width="20" height="20">
            <path fill="currentColor" d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z" />
          </svg>
        </button>
      </header>

      <div className={styles.body}>
        <section className={styles.tiles}>
          <Tile label="Questions" value={fmtN(rows.length)} sub={rows.length - finished.length ? `${rows.length - finished.length} en cours ou annulée(s)` : undefined} />
          <Tile label="Réussies" value={fmtN(done.length)} sub={finished.length ? `${fmtPct(successRate)} des terminées` : undefined} />
          <Tile label="Premier mot (médiane)" value={fmtS(percentile(firstWord, 0.5))} sub={firstWord.length ? `p95 ${fmtS(percentile(firstWord, 0.95))}` : undefined} />
          <Tile label="Réponse complète (médiane)" value={fmtS(percentile(lat, 0.5))} sub={lat.length ? `p95 ${fmtS(percentile(lat, 0.95))}` : undefined} />
          <Tile label="Jetons" value={fmtN(totalTokens)} sub={done.length ? `~${fmtN(Math.round(totalTokens / done.length))} / réponse` : undefined} />
          <Tile label="Requêtes SPARQL" value={fmtN(totalSparql)} sub={rows.length ? `${(totalSparql / rows.length).toFixed(1)} / question` : undefined} />
          <Tile label="Appels d'outils" value={fmtN(totalCalls)} sub={rows.length ? `${(totalCalls / rows.length).toFixed(1)} / question` : undefined} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>
            {selected && selected.id !== rows.at(-1)?.id ? "Réponse sélectionnée" : "Dernière réponse"}
          </h4>
          <ToolBreakdown row={selected} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>Objectifs de service</h4>
          <SlaRow label={`Réponse en moins de ${SLA.latencyMs / 1000} s`} target={SLA.latencyShare} actual={latencyOk} />
          <SlaRow label="Taux de réussite" target={SLA.successRate} actual={successRate} />
          <SlaRow label="Réponses fondées sur les registres" target={SLA.groundedRate} actual={groundedRate} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>Latence par question</h4>
          <LatencyChart rows={rows} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>Consommation de jetons</h4>
          <dl className={styles.tokens}>
            <div><dt>Entrée</dt><dd>{fmtN(usage.input)}</dd></div>
            <div><dt>Lus en cache</dt><dd>{fmtN(usage.cacheRead)}</dd></div>
            <div><dt>Écrits en cache</dt><dd>{fmtN(usage.cacheWrite)}</dd></div>
            <div><dt>Sortie</dt><dd>{fmtN(usage.output)}</dd></div>
          </dl>
          <div className={styles.cacheBar} title="Part des jetons d'entrée servis par le cache">
            <div style={{ width: `${(cacheShare ?? 0) * 100}%` }} />
          </div>
          <p className={styles.caption}>Taux de cache : {fmtPct(cacheShare)} des jetons d'entrée</p>
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>Historique</h4>
          {rows.length === 0 ? (
            <p className={styles.empty}>Aucune question pour l'instant.</p>
          ) : (
            <ul className={styles.log}>
              {[...rows].reverse().map((r) => (
                <li
                  key={r.id}
                  className={`${styles.logItem} ${selected?.id === r.id ? styles.logItemActive : ""}`}
                  onClick={() => setSelectedId(r.id)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setSelectedId(r.id)}
                  tabIndex={0}
                  role="button"
                  aria-pressed={selected?.id === r.id}
                >
                  <span className={`${styles.status} ${styles[`status_${r.status}`]}`}>{STATUS_LABEL[r.status]}</span>
                  <span className={styles.logQuestion} title={r.question}>{r.question}</span>
                  <span className={styles.logMeta}>
                    {r.status === "running" ? "…" : fmtS(r.ms)}
                    {r.firstWordMs !== undefined && ` (1er mot ${fmtS(r.firstWordMs)})`}
                    {r.tokens > 0 && ` · ${fmtN(r.tokens)} j.`}
                    {` · ${r.queries} SPARQL · ${r.calls} appel${r.calls > 1 ? "s" : ""}`}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </aside>
  );
}
