// Interface language (French or English). The choice is kept in localStorage; the first visit follows the
// browser (French for a French-speaking browser, English otherwise). The agent answers in the same language
// (the `language` field of /api/ask). No library: two dictionaries with the same keys, checked by TypeScript.
import { createContext, useContext } from "react";

export type Lang = "fr" | "en";
export const STORAGE_KEY = "rcnum.lang";

const fr = {
  // page
  "meta.description": "Assistant de recherche sur les Registres du Conseil de Genève (1545-1550)",
  "header.project": "Le projet RCnum",
  "header.logo": "Assistant RCnum",
  "header.language": "Langue de l'interface et des réponses",
  "chat.title": "Assistant RCnum",
  "chat.subtitle": "Posez-moi vos questions sur les Registres du Conseil de Genève (1545-1550).",
  "chat.placeholder": "Posez votre question...",
  "chat.send": "Envoyer",
  "chat.stop": "Arrêter",
  "chat.new": "Nouvelle conversation",
  "chat.metrics": "Métriques de la session",
  "chat.metricsClose": "Fermer les métriques",
  "chat.disclaimer":
    "Réponses générées par une IA (Claude, Anthropic) à partir des registres : vérifiez les sources citées. N'indiquez pas de données personnelles.",
  "chat.ungrounded": "Réponse donnée sans consultation des registres.",
  "chat.cached": "Réponse déjà donnée à cette question, servie depuis le cache.",
  "chat.sources": "Sources",
  "chat.citedOnly": "Seulement les sources citées",
  "chat.allSources": "Tous les documents consultés ({n})",
  "chat.persons": "Personnes : {names}",
  "chat.graphLoading": "Chargement du graphe…",
  // live status
  "status.search_entities": "Identification des personnes et des lieux…",
  "status.search_registers": "Recherche dans les registres…",
  "status.get_sessions": "Consultation des séances…",
  "status.find_mentions": "Recherche des mentions…",
  "status.get_objet": "Lecture des procès-verbaux…",
  "status.describe_entity": "Consultation des fiches…",
  "status.get_graph_schema": "Préparation d'une requête…",
  "status.sparql_query": "Interrogation structurée des registres…",
  "status.searching": "Recherche…",
  "status.analysing": "Analyse des documents…",
  "status.starting": "L'historien prépare son enquête…",
  // errors
  "error.interrupted": "La réponse a été interrompue.",
  "error.cancelled": "Question annulée.",
  "error.technical": "Désolé, l'historien a rencontré un problème technique : {message}",
  "error.tooMany": "Trop de questions en peu de temps. Réessayez dans une minute.",
  "error.http": "Erreur {status}",
  "error.noStream": "Le flux n'est pas pris en charge par ce navigateur.",
  // footer, 404
  "footer.privacy":
    "Les questions posées à l'assistant sont transmises au service de langage Claude (Anthropic) pour produire la réponse. N'y indiquez pas de données personnelles.",
  "footer.site": "Site du projet",
  "notFound.title": "Page introuvable",
  "notFound.back": "Retour à l'assistant",
  // person graph
  "graph.person": "Personne",
  "graph.surname": "Patronyme",
  "graph.group": "Ensemble",
  "graph.objet": "Objet",
  "graph.fit": "Recentrer",
  "graph.expand": "Plein écran",
  "graph.collapse": "Réduire",
  "graph.aria": "Graphe des personnes",
  "graph.label": "libellé",
  "graph.close": "Fermer",
  "graph.legend":
    "Liens issus de l'index des personnes (1536-1544) ; « ? » : lien incertain dans l'index. Les objets sont reliés à une personne quand l'annotation la désigne, sinon à son patronyme.",
  // metrics panel
  "metrics.title": "Métriques",
  "metrics.aria": "Métriques de la session",
  "metrics.session": "Session en cours",
  "metrics.running": "Question en cours · ",
  "metrics.close": "Fermer",
  "metrics.questions": "Questions",
  "metrics.questionsSub": "{n} en cours ou annulée(s)",
  "metrics.succeeded": "Réussies",
  "metrics.succeededSub": "{pct} des terminées",
  "metrics.firstWord": "Premier mot (médiane)",
  "metrics.fullAnswer": "Réponse complète (médiane)",
  "metrics.tokens": "Jetons",
  "metrics.perAnswer": "~{n} / réponse",
  "metrics.sparql": "Requêtes SPARQL",
  "metrics.perQuestion": "{n} / question",
  "metrics.toolCalls": "Appels d'outils",
  "metrics.selectedAnswer": "Réponse sélectionnée",
  "metrics.lastAnswer": "Dernière réponse",
  "metrics.latency": "Latence par question",
  "metrics.latencyEmpty": "Les latences apparaîtront après la première réponse.",
  "metrics.latencyHover": "Survolez une barre pour le détail",
  "metrics.tokenUse": "Consommation de jetons",
  "metrics.input": "Entrée",
  "metrics.cacheRead": "Lus en cache",
  "metrics.cacheWrite": "Écrits en cache",
  "metrics.output": "Sortie",
  "metrics.cacheShareTitle": "Part des jetons d'entrée servis par le cache",
  "metrics.cacheShare": "Taux de cache : {pct} des jetons d'entrée",
  "metrics.history": "Historique",
  "metrics.noQuestion": "Aucune question pour l'instant.",
  "metrics.firstWordShort": "1er mot {s}",
  "metrics.tokensShort": "{n} j.",
  "metrics.calls": "{n} appel(s)",
  "metrics.breakdownEmpty": "Le détail apparaîtra après la première question.",
  "metrics.sparqlQueries": "requête(s) SPARQL",
  "metrics.toolCallsShort": "appel(s) d'outils",
  "metrics.steps": "étape(s)",
  "metrics.inProgress": "En cours…",
  "metrics.noQuery": "Aucune requête au graphe pour cette réponse.",
  "metrics.tool": "Outil",
  "metrics.graphQueriesTitle": "Requêtes faites après la réponse pour dessiner le graphe",
  "metrics.toolErrors": "{n} appel(s) en erreur (relancé(s) par l'agent)",
  "metrics.status.running": "En cours",
  "metrics.status.done": "Réussie",
  "metrics.status.error": "Échec",
  "metrics.status.cancelled": "Annulée",
  "tool.sparql_query": "Requête SPARQL",
  "tool.search_registers": "Recherche plein texte",
  "tool.search_entities": "Recherche d'entités",
  "tool.get_objet": "Lecture d'objet",
  "tool.get_sessions": "Séances par date",
  "tool.find_mentions": "Mentions d'entité",
  "tool.describe_entity": "Fiche d'entité",
  "tool.get_graph_schema": "Schéma du graphe",
  "tool.get_person_graph": "Graphe de personnes",
  "tool.find_persons_in_text": "Personnes dans un texte",
  "tool.person_graph": "Graphe affiché",
};

export type Key = keyof typeof fr;

const en: Record<Key, string> = {
  "meta.description": "Research assistant for the Geneva council registers (Registres du Conseil, 1545-1550)",
  "header.project": "The RCnum project",
  "header.logo": "RCnum Assistant",
  "header.language": "Language of the interface and the answers",
  "chat.title": "RCnum Assistant",
  "chat.subtitle": "Ask me about the Registers of the Geneva Council (1545-1550).",
  "chat.placeholder": "Ask your question...",
  "chat.send": "Send",
  "chat.stop": "Stop",
  "chat.new": "New conversation",
  "chat.metrics": "Session metrics",
  "chat.metricsClose": "Close the metrics",
  "chat.disclaimer":
    "Answers generated by an AI (Claude, Anthropic) from the registers: check the sources cited. Do not enter personal data.",
  "chat.ungrounded": "Answer given without consulting the registers.",
  "chat.cached": "This question was answered before; the answer comes from the cache.",
  "chat.sources": "Sources",
  "chat.citedOnly": "Cited sources only",
  "chat.allSources": "All documents consulted ({n})",
  "chat.persons": "People: {names}",
  "chat.graphLoading": "Loading the graph…",
  "status.search_entities": "Identifying people and places…",
  "status.search_registers": "Searching the registers…",
  "status.get_sessions": "Looking up the sittings…",
  "status.find_mentions": "Finding mentions…",
  "status.get_objet": "Reading the minutes…",
  "status.describe_entity": "Reading the index entries…",
  "status.get_graph_schema": "Preparing a query…",
  "status.sparql_query": "Querying the registers…",
  "status.searching": "Searching…",
  "status.analysing": "Analysing the documents…",
  "status.starting": "The historian is starting the research…",
  "error.interrupted": "The answer was interrupted.",
  "error.cancelled": "Question cancelled.",
  "error.technical": "Sorry, the historian ran into a technical problem: {message}",
  "error.tooMany": "Too many questions in a short time. Try again in a minute.",
  "error.http": "Error {status}",
  "error.noStream": "This browser does not support streaming.",
  "footer.privacy":
    "Questions asked to the assistant are sent to the Claude language service (Anthropic) to produce the answer. Do not enter personal data.",
  "footer.site": "Project website",
  "notFound.title": "Page not found",
  "notFound.back": "Back to the assistant",
  "graph.person": "Person",
  "graph.surname": "Surname",
  "graph.group": "Group",
  "graph.objet": "Entry",
  "graph.fit": "Re-centre",
  "graph.expand": "Full screen",
  "graph.collapse": "Exit full screen",
  "graph.aria": "Graph of the people",
  "graph.label": "label",
  "graph.close": "Close",
  "graph.legend":
    'Links from the person index (1536-1544); "?": uncertain link in the index. Entries are linked to a person when the annotation names them, otherwise to their surname. Relationship types keep the names of the RCnum index (e.g. SA_FEMME: his wife).',
  "metrics.title": "Metrics",
  "metrics.aria": "Session metrics",
  "metrics.session": "Current session",
  "metrics.running": "Question in progress · ",
  "metrics.close": "Close",
  "metrics.questions": "Questions",
  "metrics.questionsSub": "{n} in progress or cancelled",
  "metrics.succeeded": "Succeeded",
  "metrics.succeededSub": "{pct} of those finished",
  "metrics.firstWord": "First word (median)",
  "metrics.fullAnswer": "Full answer (median)",
  "metrics.tokens": "Tokens",
  "metrics.perAnswer": "~{n} / answer",
  "metrics.sparql": "SPARQL queries",
  "metrics.perQuestion": "{n} / question",
  "metrics.toolCalls": "Tool calls",
  "metrics.selectedAnswer": "Selected answer",
  "metrics.lastAnswer": "Last answer",
  "metrics.latency": "Latency per question",
  "metrics.latencyEmpty": "Latencies will appear after the first answer.",
  "metrics.latencyHover": "Hover over a bar for details",
  "metrics.tokenUse": "Token use",
  "metrics.input": "Input",
  "metrics.cacheRead": "Read from cache",
  "metrics.cacheWrite": "Written to cache",
  "metrics.output": "Output",
  "metrics.cacheShareTitle": "Share of input tokens served from the cache",
  "metrics.cacheShare": "Cache rate: {pct} of input tokens",
  "metrics.history": "History",
  "metrics.noQuestion": "No question yet.",
  "metrics.firstWordShort": "1st word {s}",
  "metrics.tokensShort": "{n} tok.",
  "metrics.calls": "{n} call(s)",
  "metrics.breakdownEmpty": "Details will appear after the first question.",
  "metrics.sparqlQueries": "SPARQL quer(ies)",
  "metrics.toolCallsShort": "tool call(s)",
  "metrics.steps": "step(s)",
  "metrics.inProgress": "In progress…",
  "metrics.noQuery": "No graph query for this answer.",
  "metrics.tool": "Tool",
  "metrics.graphQueriesTitle": "Queries made after the answer to draw the graph",
  "metrics.toolErrors": "{n} failed call(s) (retried by the agent)",
  "metrics.status.running": "Running",
  "metrics.status.done": "Succeeded",
  "metrics.status.error": "Failed",
  "metrics.status.cancelled": "Cancelled",
  "tool.sparql_query": "SPARQL query",
  "tool.search_registers": "Full-text search",
  "tool.search_entities": "Entity search",
  "tool.get_objet": "Read an entry",
  "tool.get_sessions": "Sittings by date",
  "tool.find_mentions": "Entity mentions",
  "tool.describe_entity": "Index entry",
  "tool.get_graph_schema": "Graph schema",
  "tool.get_person_graph": "Person graph",
  "tool.find_persons_in_text": "People in a text",
  "tool.person_graph": "Graph shown",
};

const DICTIONARIES: Record<Lang, Record<Key, string>> = { fr, en };

/** Translate a key, replacing {name} placeholders. */
export function translate(lang: Lang, key: Key, vars: Record<string, string | number> = {}): string {
  return DICTIONARIES[lang][key].replace(/\{(\w+)\}/g, (_, name: string) => String(vars[name] ?? `{${name}}`));
}

/** Locale for numbers and dates. */
export const LOCALE: Record<Lang, string> = { fr: "fr-CH", en: "en-GB" };

export function initialLang(): Lang {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved === "fr" || saved === "en") return saved;
  return navigator.language.toLowerCase().startsWith("fr") ? "fr" : "en";
}

export interface LangContext {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: Key, vars?: Record<string, string | number>) => string;
}

export const LangContextObject = createContext<LangContext | null>(null);

export function useI18n(): LangContext {
  const ctx = useContext(LangContextObject);
  if (!ctx) throw new Error("useI18n outside LangProvider");
  return ctx;
}
