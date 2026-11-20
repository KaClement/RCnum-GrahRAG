"""Static description of the graph, given to agents for text-to-SPARQL."""

from .sparql import PREFIXES

SCHEMA_GUIDE = (
    """# RCnum knowledge graph: schema guide

Minutes of the Geneva city council (Registres du Conseil), 1545-1550, in
Middle French. Read-only SPARQL 1.1 (Apache Jena). Queries without GRAPH see the
union of all named graphs.

## Prefixes (pre-declared: you may omit them)
"""
    + "\n".join(f"PREFIX {p}: <{ns}>" for p, ns in PREFIXES.items())
    + """

## Council registers
rc:Registre  --rc:séance-->  rc:Seance       (one council sitting)
rc:Seance    rc:date xsd:date ; rc:date_txt TEXT ; rc:folio_debut "39_f85v°" ; rc:seqno int
rc:Seance    --rc:partie-->  rc:Partie       (attendance block + section of a sitting)
rc:Seance    --rc:objet-->   rc:Objet        (one agenda item / decision)
rc:Partie    --rc:objet-->   rc:Objet
rc:Partie    rc:titre TEXT ; rc:nom_participant TEXT (attendees) ;
             rc:position_participant [ rc:colonne int ; rc:ligne int ; rc:nom_participant TEXT ]
rc:Objet     rdfs:label ; rc:lemme TEXT (heading) ; rc:texte TEXT (body) ; rc:folio_debut ; rc:seqno

TEXT is a versioned text node, never a plain string:
    ?objet rc:texte ?t . ?t rc:contenu ?body ; rc:version ?v ; rc:langue "frm" .
rc:version values:
  "1"           1545 only: raw diplomatic transcription (lower case, no punctuation)
  "3b"          1545 only: modernised spelling (best for reading and keyword search)
  "4"           1545 only, ~230 items: short modern-French summary
  "unspecified" 1546-1550: edited transcription in original spelling
Always filter or group by rc:version, otherwise each item appears once per version.

IRIs: doc:REG-39 (register), doc:S-39-1 (sitting), doc:P-39-1-1 (partie),
doc:O-39-001-01 (objet, 1545) / doc:O-40-228-1 (1546+), text nodes doc:O-.../texte/3b.

## Named-entity annotations (1545, version "3b" texts only)
?t rc:contenu_tag ?tei   TEI fragment: <name type="person|place" ref="IRI">..</name> plus
                         <certainty target="#E1" degree="0.94"/>. person refs point to a
                         rc:Personne (pers:) when resolved, otherwise to a rc:Patronyme
                         (pat:, a surname, not an individual); place refs to a topo: place.
Automatic and noisy: use a confidence threshold (>= 0.8).

## Authority files
rc:Patronyme  rdfs:label "CHAPUIS" ; rc:variante "CHAPPUYS" ; rc:individu rc:Personne
rc:Personne   rdfs:label "GINDRON, Guy" ; rc:prenom ; rc:qualite "free text, with year" ;
              kinship: rc:fils_de, rc:fille_de, rc:père_de, rc:frère_de, rc:ses_enfants ...
topo:Entite_Geographique  rdfs:label ; topo:nom_actuel ; topo:rc_toponyme (historical spellings) ;
              topo:pays ; topo:canton ; topo:departement ; topo:commune
The person index covers 1536-1544: persons are linked to 1545 texts only through the NER
layer (directly or via their surname). For 1546-1550 use text search.

## Provenance
GRAPH graph:meta { ?release dcterms:identifier ?id } : release id, sources, licences.
Named graphs: graph:registre/1545 ... graph:registre/1550, graph:personnes, graph:toponymes,
graph:annotation/ner/1545, graph:ontology/*.

## Example: items of a given day, modernised text
SELECT ?objet ?titre ?texte WHERE {
  ?s a rc:Seance ; rc:date "1545-06-25"^^xsd:date ; rc:objet ?objet .
  ?objet rc:lemme [ rc:version "3b" ; rc:contenu ?titre ] ;
         rc:texte [ rc:version "3b" ; rc:contenu ?texte ] .
}
"""
)
