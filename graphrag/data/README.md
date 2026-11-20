# Data

## Landing zone (`landing/`)

Source RDF files are copied here by hand, keeping their original folder layout
(`registres/`, `personnes/`, `toponymes/`, `ontologies/…`). This folder is not
committed to git (size, and licences still to be confirmed); only the checksums are.

Rules enforced by `rcnum-kg check` (and before every build):

1. Every file in `landing/` is listed in `manifest.yaml`, under `sources` (ingested)
   or `excluded` (with a reason). Unlisted files fail the build.
2. Every file matches its checksum in `manifest.lock.json`. A file that changes
   silently fails the build until you review the change and run `rcnum-kg lock`.
3. Two sources never have identical content.

## Workflow for new data

```bash
cp ~/Downloads/RC1551.ttl data/landing/registres/
$EDITOR data/manifest.yaml        # add a source: id, path, kind, graph (+ text_version if flat text)
make kg-lock                      # prints added/changed/removed files
make kg                           # build, then publish only if the quality gates pass
```

Read `build/releases/<id>/report.md` after every build: it lists each
normalisation action and every warning, with examples.

## Source kinds

| kind | blank nodes | use for |
|---|---|---|
| `ontology` | kept, with stable labels (OWL axioms need them) | OWL/RDFS vocabularies |
| `instances` | replaced by stable IRIs | registers, persons, places |
| `annotation` | replaced by stable IRIs, then only `keep_predicates` kept | layers added on top of existing nodes (NER …) |
