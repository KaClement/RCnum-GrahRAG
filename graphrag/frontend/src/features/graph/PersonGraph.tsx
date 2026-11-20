// Person graph under an answer, drawn like the Neo4j Browser: coloured circles with captions,
// grey arrows with relationship types, label pills, property inspector, drag / zoom / pan.
import { drag } from "d3-drag";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import { select } from "d3-selection";
import "d3-transition"; // adds .transition() to selections
import { zoom, zoomIdentity, type ZoomBehavior } from "d3-zoom";
import { useEffect, useMemo, useRef, useState } from "react";
import type { GraphEdge, GraphNode, PersonGraph as GraphData } from "../../lib/agentApi";
import styles from "./PersonGraph.module.css";

// Neo4j Browser default palette (fill, border, caption colour)
const KIND_STYLE: Record<GraphNode["kind"], { name: string; fill: string; stroke: string; text: string }> = {
  person: { name: "Personne", fill: "#F79767", stroke: "#F36924", text: "#FFFFFF" },
  surname: { name: "Patronyme", fill: "#57C7E3", stroke: "#23B3D7", text: "#2A2C34" },
  group: { name: "Ensemble", fill: "#D9C8AE", stroke: "#C0A378", text: "#2A2C34" },
  objet: { name: "Objet", fill: "#8DCC93", stroke: "#5DB665", text: "#2A2C34" },
};
const RADIUS: Record<GraphNode["kind"], number> = { person: 26, surname: 22, group: 22, objet: 22 };
const HEIGHT = 380;

type SimNode = GraphNode & SimulationNodeDatum & { r: number };
type SimLink = SimulationLinkDatum<SimNode> & GraphEdge & { curve: number };

function captionLines(label: string, r: number): string[] {
  const max = Math.max(6, Math.floor(r / 3.1));
  const words = label.split(/\s+/);
  const lines: string[] = [];
  let line = "";
  for (const w of words) {
    if (!line) line = w;
    else if ((line + " " + w).length <= max) line += " " + w;
    else {
      lines.push(line);
      line = w;
    }
  }
  if (line) lines.push(line);
  const clipped = lines.slice(0, 3).map((l) => (l.length > max ? l.slice(0, max - 1) + "…" : l));
  if (lines.length > 3) clipped[2] = clipped[2].replace(/…?$/, "…");
  return clipped;
}

const typeLabel = (t: string) => t.replace(/_/g, " ").toLowerCase();

export default function PersonGraph({ graph }: { graph: GraphData }) {
  const svgRef = useRef<SVGSVGElement>(null);
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const fitTransform = useRef(zoomIdentity);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [expanded, setExpanded] = useState(false);

  const counts = useMemo(() => {
    const kinds = new Map<GraphNode["kind"], number>();
    graph.nodes.forEach((n) => kinds.set(n.kind, (kinds.get(n.kind) ?? 0) + 1));
    const types = new Map<string, number>();
    graph.edges.forEach((e) => types.set(e.type, (types.get(e.type) ?? 0) + 1));
    return { kinds: [...kinds.entries()], types: [...types.entries()].sort((a, b) => b[1] - a[1]) };
  }, [graph]);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const width = svg.clientWidth || 700;
    const height = svg.clientHeight || HEIGHT;
    const root = select(svg);
    root.selectAll("*").remove();

    const nodes: SimNode[] = graph.nodes.map((n) => ({ ...n, r: RADIUS[n.kind] + (n.centre ? 6 : 0) }));
    const byId = new Map(nodes.map((n) => [n.id, n]));
    // parallel / reciprocal edges between the same pair are drawn as arcs
    const pairCount = new Map<string, number>();
    const links: SimLink[] = graph.edges
      .filter((e) => byId.has(e.source) && byId.has(e.target))
      .map((e) => {
        const key = [e.source, e.target].sort().join("|");
        const i = pairCount.get(key) ?? 0;
        pairCount.set(key, i + 1);
        return { ...e, curve: i };
      });
    links.forEach((l) => {
      const total = pairCount.get([l.source as string, l.target as string].sort().join("|")) ?? 1;
      const sign = (l.source as string) < (l.target as string) ? 1 : -1;
      l.curve = total === 1 ? 0 : sign * (l.curve - (total - 1) / 2 || 0.5) * 40;
    });

    const defs = root.append("defs");
    defs
      .append("marker")
      .attr("id", "arrow")
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 10)
      .attr("markerWidth", 7)
      .attr("markerHeight", 7)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")
      .attr("fill", "#A5ABB6");

    const layer = root.append("g");
    const zoomer = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.2, 4])
      .on("zoom", (event) => layer.attr("transform", event.transform));
    zoomRef.current = zoomer;
    root.call(zoomer).on("dblclick.zoom", null);
    root.on("click", (event) => {
      if (event.target === svg) setSelected(null);
    });

    const linkG = layer.append("g").selectAll("g").data(links).join("g").attr("class", styles.link);
    const linkPath = linkG
      .append("path")
      .attr("fill", "none")
      .attr("stroke", "#A5ABB6")
      .attr("stroke-width", 1.5)
      .attr("stroke-dasharray", (d) => (d.ambiguous ? "5 4" : null))
      .attr("marker-end", "url(#arrow)");
    const linkText = linkG
      .append("text")
      .attr("class", styles.linkLabel)
      .attr("text-anchor", "middle")
      .attr("dy", -3)
      .text((d) => (d.ambiguous ? `${d.type} ?` : d.type));

    const nodeG = layer
      .append("g")
      .selectAll<SVGGElement, SimNode>("g")
      .data(nodes)
      .join("g")
      .attr("class", styles.node)
      .style("cursor", "pointer")
      .on("click", (event, d) => {
        event.stopPropagation();
        setSelected(graph.nodes.find((n) => n.id === d.id) ?? null);
        nodeG.classed(styles.selected, (n) => n.id === d.id);
      })
      .on("mouseenter", (_, d) => {
        linkG.classed(styles.dim, (l) => (l.source as SimNode).id !== d.id && (l.target as SimNode).id !== d.id);
      })
      .on("mouseleave", () => linkG.classed(styles.dim, false));

    nodeG
      .append("circle")
      .attr("class", styles.halo)
      .attr("r", (d) => d.r + 6);
    nodeG
      .append("circle")
      .attr("r", (d) => d.r)
      .attr("fill", (d) => KIND_STYLE[d.kind].fill)
      .attr("stroke", (d) => KIND_STYLE[d.kind].stroke)
      .attr("stroke-width", (d) => (d.centre ? 4 : 2));
    nodeG.each(function (d) {
      const lines = captionLines(d.label, d.r);
      const text = select(this)
        .append("text")
        .attr("class", styles.caption)
        .attr("fill", KIND_STYLE[d.kind].text)
        .attr("text-anchor", "middle");
      lines.forEach((line, i) =>
        text
          .append("tspan")
          .attr("x", 0)
          .attr("y", (i - (lines.length - 1) / 2) * 11 + 3.5)
          .text(line),
      );
      select(this).append("title").text(d.label);
    });

    const simulation = forceSimulation<SimNode>(nodes)
      .force(
        "link",
        forceLink<SimNode, SimLink>(links)
          .id((d) => d.id)
          .distance((l) => ((l.source as SimNode).r + (l.target as SimNode).r) * 2.2),
      )
      .force("charge", forceManyBody().strength(-500))
      .force("center", forceCenter(width / 2, height / 2))
      .force(
        "collide",
        forceCollide<SimNode>().radius((d) => d.r + 14),
      );

    nodeG.call(
      drag<SVGGElement, SimNode>()
        .on("start", (event, d) => {
          if (!event.active) simulation.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (event, d) => {
          d.fx = event.x;
          d.fy = event.y;
        })
        .on("end", (event) => {
          if (!event.active) simulation.alphaTarget(0);
          // like Neo4j, a dragged node stays where it was dropped
        }),
    );

    const render = () => {
      linkPath.attr("d", (l) => {
        const s = l.source as SimNode;
        const t = l.target as SimNode;
        const dx = t.x! - s.x!;
        const dy = t.y! - s.y!;
        const len = Math.hypot(dx, dy) || 1;
        const [ux, uy] = [dx / len, dy / len];
        const [sx, sy] = [s.x! + ux * s.r, s.y! + uy * s.r];
        const [tx, ty] = [t.x! - ux * (t.r + 2), t.y! - uy * (t.r + 2)];
        if (!l.curve) return `M${sx},${sy}L${tx},${ty}`;
        const [mx, my] = [(sx + tx) / 2 - uy * l.curve, (sy + ty) / 2 + ux * l.curve];
        return `M${sx},${sy}Q${mx},${my} ${tx},${ty}`;
      });
      linkText.attr("transform", (l) => {
        const s = l.source as SimNode;
        const t = l.target as SimNode;
        const dx = t.x! - s.x!;
        const dy = t.y! - s.y!;
        const len = Math.hypot(dx, dy) || 1;
        const [mx, my] = [(s.x! + t.x!) / 2 - (dy / len) * l.curve * 0.5, (s.y! + t.y!) / 2 + (dx / len) * l.curve * 0.5];
        let angle = (Math.atan2(dy, dx) * 180) / Math.PI;
        if (angle > 90 || angle < -90) angle += 180; // keep text upright
        return `translate(${mx},${my}) rotate(${angle})`;
      });
      nodeG.attr("transform", (d) => `translate(${d.x},${d.y})`);
    };

    // Settle the layout before the first paint, fit it to the frame, then stay interactive.
    simulation.stop();
    simulation.tick(300);
    render();
    simulation.on("tick", render);
    {
      const xs = nodes.map((n) => n.x!);
      const ys = nodes.map((n) => n.y!);
      const [x0, x1, y0, y1] = [Math.min(...xs) - 40, Math.max(...xs) + 40, Math.min(...ys) - 40, Math.max(...ys) + 40];
      const scale = Math.min(1.4, 0.95 / Math.max((x1 - x0) / width, (y1 - y0) / height));
      const transform = zoomIdentity
        .translate(width / 2, height / 2)
        .scale(scale)
        .translate(-(x0 + x1) / 2, -(y0 + y1) / 2);
      fitTransform.current = transform;
      root.call(zoomer.transform, transform);
    }

    return () => {
      simulation.stop();
    };
  }, [graph, expanded]);

  const fit = () => {
    const svg = svgRef.current;
    if (svg && zoomRef.current) select(svg).transition().duration(300).call(zoomRef.current.transform, fitTransform.current);
  };

  return (
    <div className={`${styles.wrapper} ${expanded ? styles.expanded : ""}`}>
      <div className={styles.toolbar}>
        <div className={styles.pills}>
          {counts.kinds.map(([kind, n]) => (
            <span
              key={kind}
              className={styles.pill}
              style={{ background: KIND_STYLE[kind].fill, color: KIND_STYLE[kind].text }}
            >
              {KIND_STYLE[kind].name} ({n})
            </span>
          ))}
          {counts.types.map(([type, n]) => (
            <span key={type} className={styles.relPill} title={typeLabel(type)}>
              {type} ({n})
            </span>
          ))}
        </div>
        <div className={styles.actions}>
          <button onClick={fit} title="Recentrer" aria-label="Recentrer">
            <svg viewBox="0 0 24 24" width="16" height="16">
              <path fill="currentColor" d="M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm-7 7H3v4a2 2 0 0 0 2 2h4v-2H5v-4zM5 5h4V3H5a2 2 0 0 0-2 2v4h2V5zm14-2h-4v2h4v4h2V5a2 2 0 0 0-2-2zm0 16h-4v2h4a2 2 0 0 0 2-2v-4h-2v4z" />
            </svg>
          </button>
          <button
            onClick={() => setExpanded(!expanded)}
            title={expanded ? "Réduire" : "Plein écran"}
            aria-label={expanded ? "Réduire" : "Plein écran"}
          >
            <svg viewBox="0 0 24 24" width="16" height="16">
              <path
                fill="currentColor"
                d={
                  expanded
                    ? "M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z"
                    : "M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z"
                }
              />
            </svg>
          </button>
        </div>
      </div>
      <div className={styles.canvas}>
        <svg ref={svgRef} width="100%" height={expanded ? "100%" : HEIGHT} role="img" aria-label="Graphe des personnes" />
        {selected && <Inspector node={selected} onClose={() => setSelected(null)} />}
      </div>
      <p className={styles.legend}>
        Liens issus de l'index des personnes (1536-1544) ; « ? » : lien incertain dans l'index. Les objets sont reliés
        à une personne quand l'annotation la désigne, sinon à son patronyme.
      </p>
    </div>
  );
}

function Inspector({ node, onClose }: { node: GraphNode; onClose: () => void }) {
  const style = KIND_STYLE[node.kind];
  const entries = Object.entries(node.properties).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  return (
    <div className={styles.inspector}>
      <div className={styles.inspectorHeader}>
        <span className={styles.pill} style={{ background: style.fill, color: style.text }}>
          {style.name}
        </span>
        <button onClick={onClose} aria-label="Fermer">
          <svg viewBox="0 0 24 24" width="14" height="14">
            <path fill="currentColor" d="M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z" />
          </svg>
        </button>
      </div>
      <table>
        <tbody>
          <tr>
            <th>&lt;id&gt;</th>
            <td>{node.id}</td>
          </tr>
          <tr>
            <th>libellé</th>
            <td>{node.label}</td>
          </tr>
          {entries.map(([key, value]) => (
            <tr key={key}>
              <th>{key}</th>
              <td>
                {Array.isArray(value) ? (
                  <ul>
                    {value.map((v) => (
                      <li key={v}>{v}</li>
                    ))}
                  </ul>
                ) : (
                  value
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
