import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
// Side panel "Analyse de l'IA" (agent steps) is disabled for now; restore by uncommenting the
// blocks marked [trace panel] in this file. TraceStep.tsx and its styles are kept as they are.
// import TraceStep from "../features/chat/TraceStep"; // [trace panel]
import MetricsPanel from "../features/metrics/MetricsPanel";
import { liveStatus, streamingAnswer, useAgentChat, type Message } from "../features/chat/useAgentChat";
import { LOCALE, useI18n, type Lang } from "../i18n";
import type { Source } from "../lib/agentApi";
import styles from "./Chat.module.css";

const PersonGraph = lazy(() => import("../features/graph/PersonGraph"));

// Example questions must never come from the evaluation set (see scripts/audit_ground_truth.py).
const EXAMPLES: Record<Lang, string[]> = {
  fr: [
  "Que sait-on de Thivent Furjod ?",
  "Que décide le Conseil au sujet de la peste en 1546 ?",
  "Combien de séances le Conseil tient-il en janvier 1548 ?",
  "Que demande Calvin au Conseil en 1546 ?",
  "Pourquoi Pierre Ameaux est-il poursuivi par le Conseil ?",
  "Que sait-on d'Ami Perrin et de sa famille ?",
  "Quelles mesures le Conseil prend-il contre la sorcellerie ?",
  "Comment le Conseil réglemente-t-il les tavernes et les jeux ?",
  "Que décide le Conseil au sujet des fortifications de la ville ?",
  "Quelles affaires Genève traite-t-elle avec Berne en 1547 ?",
  "Que mentionnent les registres au sujet de la Corraterie ?",
  "Comment le Conseil vient-il en aide aux pauvres de l'hôpital ?",
  ],
  en: [
    "What do we know about Thivent Furjod?",
    "What does the Council decide about the plague in 1546?",
    "How many sittings does the Council hold in January 1548?",
    "What does Calvin ask of the Council in 1546?",
    "Why does the Council prosecute Pierre Ameaux?",
    "What do we know about Ami Perrin and his family?",
    "What measures does the Council take against witchcraft?",
    "How does the Council regulate taverns and gambling?",
    "What does the Council decide about the town's fortifications?",
    "What business does Geneva deal with Bern in 1547?",
    "What do the registers say about the Corraterie?",
    "How does the Council help the poor of the hospital?",
  ],
};

function formatDate(iso: string | null, lang: Lang): string {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(LOCALE[lang], { day: "numeric", month: "long", year: "numeric" });
}

function Sources({ sources }: { sources: Source[] }) {
  const { lang, t } = useI18n();
  const [showAll, setShowAll] = useState(false);
  const cited = sources.filter((s) => s.cited);
  const shown = showAll || cited.length === 0 ? sources : cited;
  if (!sources.length) return null;
  return (
    <div className={styles.sources}>
      <span className={styles.sectionLabel}>{t("chat.sources")}</span>
      <ul>
        {shown.map((s) => (
          <li key={s.objet} className={styles.sourceItem} title={s.objet}>
            <span className={styles.sourceCite}>{s.cite_as ?? s.folio ?? s.objet}</span>
            <span className="text-muted"> · {formatDate(s.date, lang)}</span>
            {s.heading && <span className={styles.sourceHeading}> — {s.heading}</span>}
          </li>
        ))}
      </ul>
      {sources.length > cited.length && cited.length > 0 && (
        <button className={styles.expandBtn} onClick={() => setShowAll(!showAll)}>
          {showAll ? t("chat.citedOnly") : t("chat.allSources", { n: sources.length })}
        </button>
      )}
    </div>
  );
}

// [trace panel] restore the props: { message, selected, onSelect }: { message: Message; selected: boolean; onSelect: () => void }
function BotMessage({ message }: { message: Message }) {
  const { t } = useI18n();
  const live = message.status === "running";
  const text = live ? streamingAnswer(message) : message.text;
  return (
    <div className={`${styles.message} ${styles.messageBot} ${message.status === "error" ? styles.messageError : ""}`}>
      {text ? (
        <div className={styles.answerText}>{text}</div>
      ) : (
        live && (
          <div className={styles.liveStatus}>
            <span className={styles.dot} />
            {liveStatus(message, t)}
          </div>
        )
      )}
      {!live && message.status === "done" && message.meta?.grounded === false && (
        <p className={styles.ungrounded}>{t("chat.ungrounded")}</p>
      )}
      {!live && message.status === "done" && message.meta?.cached && <p className={styles.metaText}>{t("chat.cached")}</p>}
      {!live && message.sources && <Sources sources={message.sources} />}
      {!live && message.graph && (
        <div className={styles.graphSection}>
          <span className={styles.sectionLabel}>{t("chat.persons", { names: message.graph.persons.join(", ") })}</span>
          <Suspense fallback={<p className={styles.metaText}>{t("chat.graphLoading")}</p>}>
            <PersonGraph graph={message.graph} />
          </Suspense>
        </div>
      )}
      {(message.steps?.length ?? 0) > 0 && (
        <div className={styles.messageActions}>
          {/* [trace panel]
          <button
            className={`${styles.viewTraceBtn} ${selected ? styles.activeTraceBtn : ""}`}
            onClick={onSelect}
            title="Voir la démarche de l'assistant"
          >
            <svg viewBox="0 0 24 24" width="16" height="16">
              <path
                fill="currentColor"
                d="M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5c-1.73-4.39-6-7.5-11-7.5zM12 17c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3-1.34-3-3-3z"
              />
            </svg>
            <span>Analyse IA</span>
          </button>
          */}
          {message.meta?.elapsedMs !== undefined && (
            <span className={styles.metaText}>
              {(message.meta.elapsedMs / 1000).toFixed(1)} s
            </span>
          )}
        </div>
      )}
    </div>
  );
}

function QuestionForm({ large, busy, onAsk, onStop }: { large?: boolean; busy: boolean; onAsk: (q: string) => void; onStop: () => void }) {
  const { t } = useI18n();
  const [value, setValue] = useState("");
  return (
    <form
      className={large ? styles.inputAreaLarge : styles.inputArea}
      onSubmit={(e) => {
        e.preventDefault();
        if (!value.trim() || busy) return;
        onAsk(value.trim());
        setValue("");
      }}
    >
      <input
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={t("chat.placeholder")}
        maxLength={2000}
        autoFocus
      />
      {busy ? (
        <button type="button" onClick={onStop} aria-label={t("chat.stop")} title={t("chat.stop")}>
          <svg className={styles.sendIcon} viewBox="0 0 24 24">
            <rect x="6" y="6" width="12" height="12" />
          </svg>
        </button>
      ) : (
        <button type="submit" aria-label={t("chat.send")}>
          <svg className={styles.sendIcon} viewBox="0 0 24 24">
            <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z" />
          </svg>
        </button>
      )}
    </form>
  );
}

export default function Chat() {
  const { lang, t } = useI18n();
  const { messages, busy, ask, stop, reset } = useAgentChat(lang, t);
  // [trace panel]
  // const [isPanelOpen, setIsPanelOpen] = useState(false);
  // const [selectedId, setSelectedId] = useState<number | null>(null);
  const [metricsOpen, setMetricsOpen] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const [params, setParams] = useSearchParams();
  const linkedQuestion = useRef<string | null>(null);

  // Question links: /?q=... asks the question on arrival (shareable, linkable from other pages).
  // The ref stops React's development double-run of effects from asking it twice.
  useEffect(() => {
    const q = params.get("q")?.trim();
    if (q && linkedQuestion.current !== q) {
      linkedQuestion.current = q;
      setParams({}, { replace: true });
      ask(q);
    }
  }, [params, setParams, ask]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const submit = (question: string) => {
    // setSelectedId(null); // [trace panel] follow the newest answer
    ask(question);
  };

  // [trace panel]
  // const bots = messages.filter((m) => m.sender === "bot");
  // const selected = bots.find((m) => m.id === selectedId) ?? bots.at(-1);
  // const selectedIndex = selected ? messages.indexOf(selected) : -1;
  // const relatedQuestion = selectedIndex > 0 ? messages[selectedIndex - 1].text : "";

  if (messages.length === 0) {
    return (
      <div className={styles.initialLayout}>
        <div className={styles.centeredContainer}>
          <h1 className={styles.title}>{t("chat.title")}</h1>
          <p className={styles.subtitle}>{t("chat.subtitle")}</p>
          <QuestionForm large busy={busy} onAsk={submit} onStop={stop} />
          <div className={styles.examples}>
            {EXAMPLES[lang].map((q) => (
              <button key={q} className={styles.exampleChip} onClick={() => submit(q)}>
                {q}
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.splitLayout}>
      <div className={styles.chatColumn}>
        <div className={styles.chatHeader}>
          <button className={styles.togglePanelBtn} onClick={reset} title={t("chat.new")} aria-label={t("chat.new")}>
            <svg viewBox="0 0 24 24" className={styles.panelIcon}>
              <path fill="currentColor" d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z" />
            </svg>
          </button>
          <button
            className={`${styles.togglePanelBtn} ${metricsOpen ? styles.activePanelBtn : ""}`}
            onClick={() => setMetricsOpen(!metricsOpen)}
            aria-label={t("chat.metrics")}
            aria-pressed={metricsOpen}
            title={metricsOpen ? t("chat.metricsClose") : t("chat.metrics")}
          >
            <svg viewBox="0 0 24 24" className={styles.panelIcon}>
              <path fill="currentColor" d="M5 19V9h3v10H5zm5.5 0V5h3v14h-3zM16 19v-7h3v7h-3z" />
            </svg>
          </button>
          {/* [trace panel]
          <button
            className={`${styles.togglePanelBtn} ${isPanelOpen ? styles.activePanelBtn : ""}`}
            onClick={() => setIsPanelOpen(!isPanelOpen)}
            aria-label="Afficher l'analyse"
            title={isPanelOpen ? "Fermer l'analyse" : "Ouvrir l'analyse"}
          >
            <svg viewBox="0 0 24 24" className={styles.panelIcon}>
              <path
                fill="currentColor"
                d="M3 3h18a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm1 2v14h10V5H4zm12 0v14h4V5h-4z"
              />
            </svg>
          </button>
          */}
        </div>

        <div className={styles.messageArea}>
          {messages.map((m) => (
            <div key={m.id} className={`${styles.messageRow} ${m.sender === "user" ? styles.messageRowUser : styles.messageRowBot}`}>
              {m.sender === "user" ? (
                <div className={`${styles.message} ${styles.messageUser}`}>{m.text}</div>
              ) : (
                <BotMessage
                  message={m}
                  // [trace panel]
                  // selected={isPanelOpen && selected?.id === m.id}
                  // onSelect={() => {
                  //   setSelectedId(m.id);
                  //   setIsPanelOpen(true);
                  // }}
                />
              )}
            </div>
          ))}
          <div ref={endRef} />
        </div>

        <div className={styles.inputContainer}>
          <QuestionForm busy={busy} onAsk={submit} onStop={stop} />
          <p className={styles.disclaimer}>{t("chat.disclaimer")}</p>
        </div>
      </div>

      {metricsOpen && <MetricsPanel messages={messages} onClose={() => setMetricsOpen(false)} />}

      {/* [trace panel]
      {isPanelOpen && (
        <div className={styles.panelColumn}>
          <div className={styles.panelHeader}>
            <div className={styles.panelHeaderRow}>
              <div>
                <h3>Analyse de l'IA</h3>
                {relatedQuestion && (
                  <p className={styles.traceContextText}>
                    Pour : « {relatedQuestion.length > 60 ? `${relatedQuestion.slice(0, 60)}…` : relatedQuestion} »
                  </p>
                )}
              </div>
              <button className={styles.closePanelBtn} onClick={() => setIsPanelOpen(false)} aria-label="Fermer">
                <svg viewBox="0 0 24 24" width="20" height="20">
                  <path
                    fill="currentColor"
                    d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"
                  />
                </svg>
              </button>
            </div>
          </div>
          <div className={styles.panelContent}>
            {!selected?.steps?.length ? (
              <p className={styles.emptyTraces}>En attente d'analyse...</p>
            ) : (
              selected.steps.map((step, i) => (
                <TraceStep
                  key={step.n}
                  step={step}
                  isFinal={i === selected.steps!.length - 1 && step.tools.length === 0 && selected.status === "done"}
                />
              ))
            )}
            {selected?.meta?.usage && (
              <p className={styles.metaText}>
                {selected.meta.model} · {selected.meta.usage.input_tokens ?? 0} jetons lus (
                {selected.meta.usage.cache_read_input_tokens ?? 0} en cache) · {selected.meta.usage.output_tokens ?? 0}{" "}
                écrits
              </p>
            )}
          </div>
        </div>
      )}
      */}
    </div>
  );
}
