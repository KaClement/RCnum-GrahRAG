import { useState } from "react";
import { LOCALE, useI18n, type Key, type Lang } from "../../i18n";
import type { Message } from "../chat/useAgentChat";
import styles from "./MetricsPanel.module.css";

// Reference line of the latency chart: an answer should arrive within 30 s.
const SLA = { latencyMs: 30_000 };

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

// Plain-language names for the MCP tools (each one queries the knowledge graph), in i18n.tsx.
const TOOLS = new Set(["sparql_query", "search_registers", "search_entities", "get_objet", "get_sessions", "find_mentions",
  "describe_entity", "get_graph_schema", "get_person_graph", "find_persons_in_text"]);
type T = (key: Key, vars?: Record<string, string | number>) => string;
const toolLabel = (name: string, t: T) =>
  name === PERSON_GRAPH ? t("tool.person_graph") : TOOLS.has(name) ? t(`tool.${name}` as Key) : name;

function percentile(sorted: number[], p: number): number | undefined {
  if (!sorted.length) return undefined;
  return sorted[Math.min(sorted.length - 1, Math.ceil(p * sorted.length) - 1)];
}

const fmtS = (ms?: number) => (ms === undefined ? "—" : `${(ms / 1000).toFixed(1)} s`);
const fmtN = (n: number, lang: Lang) => n.toLocaleString(LOCALE[lang]);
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

function LatencyChart({ rows }: { rows: Row[] }) {
  const { t } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  const data = rows.filter((r) => r.ms !== undefined && r.status !== "running").slice(-24);
  if (!data.length) return <p className={styles.empty}>{t("metrics.latencyEmpty")}</p>;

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
      <svg viewBox={`0 0 ${W} ${H + 1}`} className={styles.chart} role="img" aria-label={t("metrics.latency")} onMouseLeave={() => setHover(null)}>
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
          <span className={styles.muted}>{t("metrics.latencyHover")}</span>
        )}
      </div>
    </div>
  );
}

function ToolBreakdown({ row }: { row?: Row }) {
  const { t } = useI18n();
  if (!row) return <p className={styles.empty}>{t("metrics.breakdownEmpty")}</p>;
  const entries = Object.entries(row.tools).sort(
    (a, b) => b[1].queries - a[1].queries || b[1].calls - a[1].calls || a[0].localeCompare(b[0]),
  );
  const max = Math.max(1, ...entries.map(([, t]) => t.queries));
  return (
    <>
      <p className={styles.forQuestion} title={row.question}>
        « {row.question.length > 70 ? `${row.question.slice(0, 70)}…` : row.question} »
      </p>
      <div className={styles.toolStats}>
        <div>
          <span className={styles.toolStatValue}>{row.queries}</span>
          <span className={styles.toolStatLabel}>{t("metrics.sparqlQueries")}</span>
        </div>
        <div>
          <span className={styles.toolStatValue}>{row.calls}</span>
          <span className={styles.toolStatLabel}>{t("metrics.toolCallsShort")}</span>
        </div>
        <div>
          <span className={styles.toolStatValue}>{row.steps ?? "—"}</span>
          <span className={styles.toolStatLabel}>{t("metrics.steps")}</span>
        </div>
      </div>
      {entries.length === 0 ? (
        <p className={styles.empty}>{row.status === "running" ? t("metrics.inProgress") : t("metrics.noQuery")}</p>
      ) : (
        <>
          <div className={styles.toolHead}>
            <span>{t("metrics.tool")}</span>
            <span>{t("metrics.sparql")}</span>
          </div>
          <ul className={styles.toolBars}>
            {entries.map(([name, tool]) => (
              <li key={name} title={name === PERSON_GRAPH ? t("metrics.graphQueriesTitle") : name}>
                <span className={styles.toolName}>
                  {toolLabel(name, t)}
                  {tool.calls > 1 && <span className={styles.toolCalls}> ×{tool.calls}</span>}
                </span>
                <span className={styles.toolTrack}>
                  <span
                    className={`${styles.toolFill} ${name === "sparql_query" ? styles.toolFillSparql : ""}`}
                    style={{ width: `${(tool.queries / max) * 100}%` }}
                  />
                </span>
                <span className={styles.toolCount}>{tool.queries}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {row.toolErrors > 0 && (
        <p className={styles.caption}>
          {t("metrics.toolErrors", { n: row.toolErrors })}
        </p>
      )}
    </>
  );
}


export default function MetricsPanel({ messages, onClose }: { messages: Message[]; onClose: () => void }) {
  const { lang, t } = useI18n();
  const n = (x: number) => fmtN(x, lang);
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

  return (
    <aside className={styles.panel} aria-label={t("metrics.aria")}>
      <header className={styles.header}>
        <div>
          <h3 className={styles.title}>{t("metrics.title")}</h3>
          <p className={styles.subtitle}>
            {running && <span className={styles.liveDot} aria-hidden />}
            {running ? t("metrics.running") : ""}{t("metrics.session")}{model ? ` · ${model}` : ""}
          </p>
        </div>
        <button className={styles.close} onClick={onClose} aria-label={t("metrics.close")}>
          <svg viewBox="0 0 24 24" width="20" height="20">
            <path fill="currentColor" d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z" />
          </svg>
        </button>
      </header>

      <div className={styles.body}>
        <section className={styles.tiles}>
          <Tile label={t("metrics.questions")} value={n(rows.length)} sub={rows.length - finished.length ? t("metrics.questionsSub", { n: rows.length - finished.length }) : undefined} />
          <Tile label={t("metrics.succeeded")} value={n(done.length)} sub={finished.length ? t("metrics.succeededSub", { pct: fmtPct(successRate) }) : undefined} />
          <Tile label={t("metrics.firstWord")} value={fmtS(percentile(firstWord, 0.5))} sub={firstWord.length ? `p95 ${fmtS(percentile(firstWord, 0.95))}` : undefined} />
          <Tile label={t("metrics.fullAnswer")} value={fmtS(percentile(lat, 0.5))} sub={lat.length ? `p95 ${fmtS(percentile(lat, 0.95))}` : undefined} />
          <Tile label={t("metrics.tokens")} value={n(totalTokens)} sub={done.length ? t("metrics.perAnswer", { n: n(Math.round(totalTokens / done.length)) }) : undefined} />
          <Tile label={t("metrics.sparql")} value={n(totalSparql)} sub={rows.length ? t("metrics.perQuestion", { n: (totalSparql / rows.length).toFixed(1) }) : undefined} />
          <Tile label={t("metrics.toolCalls")} value={n(totalCalls)} sub={rows.length ? t("metrics.perQuestion", { n: (totalCalls / rows.length).toFixed(1) }) : undefined} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>
            {selected && selected.id !== rows.at(-1)?.id ? t("metrics.selectedAnswer") : t("metrics.lastAnswer")}
          </h4>
          <ToolBreakdown row={selected} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>{t("metrics.latency")}</h4>
          <LatencyChart rows={rows} />
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>{t("metrics.tokenUse")}</h4>
          <dl className={styles.tokens}>
            <div><dt>{t("metrics.input")}</dt><dd>{n(usage.input)}</dd></div>
            <div><dt>{t("metrics.cacheRead")}</dt><dd>{n(usage.cacheRead)}</dd></div>
            <div><dt>{t("metrics.cacheWrite")}</dt><dd>{n(usage.cacheWrite)}</dd></div>
            <div><dt>{t("metrics.output")}</dt><dd>{n(usage.output)}</dd></div>
          </dl>
          <div className={styles.cacheBar} title={t("metrics.cacheShareTitle")}>
            <div style={{ width: `${(cacheShare ?? 0) * 100}%` }} />
          </div>
          <p className={styles.caption}>{t("metrics.cacheShare", { pct: fmtPct(cacheShare) })}</p>
        </section>

        <section className={styles.section}>
          <h4 className={styles.sectionTitle}>{t("metrics.history")}</h4>
          {rows.length === 0 ? (
            <p className={styles.empty}>{t("metrics.noQuestion")}</p>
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
                  <span className={`${styles.status} ${styles[`status_${r.status}`]}`}>{t(`metrics.status.${r.status}` as Key)}</span>
                  <span className={styles.logQuestion} title={r.question}>{r.question}</span>
                  <span className={styles.logMeta}>
                    {r.status === "running" ? "…" : fmtS(r.ms)}
                    {r.firstWordMs !== undefined && ` (${t("metrics.firstWordShort", { s: fmtS(r.firstWordMs) })})`}
                    {r.tokens > 0 && ` · ${t("metrics.tokensShort", { n: n(r.tokens) })}`}
                    {` · ${r.queries} SPARQL · ${t("metrics.calls", { n: r.calls })}`}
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
