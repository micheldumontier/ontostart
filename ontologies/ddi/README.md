[![CI](https://github.com/micheldumontier/ontostart/actions/workflows/ontostart.yml/badge.svg?branch=main)](https://github.com/micheldumontier/ontostart/actions/workflows/ontostart.yml)
![Version](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/micheldumontier/9affe51b863c5144fa82d7b1d23449aa/raw/ontology-ci-version-ddi.json) ![OWL DL profile](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/micheldumontier/9affe51b863c5144fa82d7b1d23449aa/raw/ontology-ci-profile-ddi.json) ![Reasoning](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/micheldumontier/9affe51b863c5144fa82d7b1d23449aa/raw/ontology-ci-reason-ddi.json) ![FOOPS!](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/micheldumontier/9affe51b863c5144fa82d7b1d23449aa/raw/ontology-ci-foops-ddi.json)

# Drug Interaction Evidence Ontology (DDI)

> **Experimental.** This module accompanies a manuscript under review. Classes and the
> namespace may change before a 1.0 release.

A SULO/PRO extension for describing drug-drug interaction studies and their results — including **null results** — as positive assertions about what a study measured.

The point of the module is a separation. A drug label sentence such as *"no clinically significant interaction was observed"* bundles together two different things: a **measurement** (a regimen was given, an analyte was measured, an exposure ratio came out) and an **interpretation** of it (a regulator judged that ratio clinically unimportant). Recording the sentence as a negation of an interaction relation discards the first and keeps only the second, so a later reader cannot revisit the judgement. This module represents the study, the measurement and the assessment as separate entities, each with its own provenance.

| | |
|---|---|
| IRI | <https://w3id.org/ontostart/ddi/> |
| Prefix | `ddi:` |
| Documentation | [Website](https://micheldumontier.github.io/ontostart/ddi/) · [OntoSpy](https://micheldumontier.github.io/ontostart/ddi/docs/ontospy/index.html) · [pyLODE](https://micheldumontier.github.io/ontostart/ddi/docs/pylode/index.html) · [FOOPS! report](https://micheldumontier.github.io/ontostart/ddi/foops/) |
| License | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Imports | [PRO](https://w3id.org/ontostart/pro/) (which imports [SULO](https://w3id.org/sulo)) |
| Source | [`ddi.ttl`](ddi.ttl) in [`ontologies/ddi/`](https://github.com/micheldumontier/ontostart/tree/main/ontologies/ddi) |

## What it covers

37 classes, no new properties: participation reuses SULO and PRO.

| Layer | Classes |
|---|---|
| Material | `PharmaceuticalPreparation`, `SubstancePortion`, `MoietyPortion` |
| Ingredient roles | `IngredientRole`, `ActiveIngredientRole`, `InactiveIngredientRole` |
| Process | `DDIStudy`, `DrugAdministration`, `ExposureMeasurement`, `Metabolism`, `ClinicalRelevanceAssessment`, `RegimenAssessment` |
| Study roles | `PrecipitantRole`, `ObjectDrugRole`, `AnalyteRole` |
| Regimen | `Dose`, `DosesPerDay`, `NumberOfDoses`, `RouteOfAdministration` (`OralRoute`, `IntravenousRoute`, `InhalationRoute`), `FoodState` (`FedState`, `FastedState`) |
| Result | `SystemicExposure`, `PharmacologicalActivity`, `ExposureRatio`, `AUCRatio`, `CmaxRatio` |
| Interpretation | `ClinicalRelevanceJudgement`, `NoClinicallyMeaningfulChange`, `ClinicallyMeaningfulChange`, `DosingRecommendation`, `DepartsFromNormalUse`, `RegulatoryAgency` |
| Source | `LabelText` |

It follows PRO's process–role–object pattern for participation and SULO's single object literal information datum pattern for values. The interpretation layer stays separate from the result layer on purpose: `NoClinicallyMeaningfulChange` is the output of an assessment, not a property of the measurement.

## Get the ontology

The IRI resolves to the website in a browser, and to the ontology file when you ask for an RDF format:

```
curl -L -H "Accept: text/turtle" https://w3id.org/ontostart/ddi/
curl -L -H "Accept: application/rdf+xml" https://w3id.org/ontostart/ddi/
curl -L -H "Accept: application/ld+json" https://w3id.org/ontostart/ddi/
curl -L -H "Accept: application/n-triples" https://w3id.org/ontostart/ddi/
```

Each release has its own version IRI, for example `https://w3id.org/ontostart/ddi/0.1.0`. All versions are listed on the [website](https://micheldumontier.github.io/ontostart/ddi/).

## Worked examples

Three label reports encoded as nanopublications in TriG, with a patient graph and two SPARQL queries that flag differences between what a study measured and a proposed regimen, are published separately with the NullDDI dataset: <https://doi.org/10.5281/zenodo.25629323>.

Those examples also use `pro:OutputRole`, which PRO does not yet define; they load a local extension alongside the module. If OutputRole is adopted into PRO, that extension can be dropped.

## Making changes

Edit `ddi.ttl` on `main` (or a pull request) and push. The [CI](https://github.com/micheldumontier/ontostart/actions/workflows/ontostart.yml) then:

1. checks the OWL 2 DL profile and consistency (ROBOT with HermiT),
2. bumps the patch version and commits it, with the Turtle, RDF/XML, JSON-LD and N-Triples files under `versions/`,
3. regenerates the OntoSpy and pyLODE documentation and the FOOPS! FAIRness report,
4. publishes everything to the [website](https://micheldumontier.github.io/ontostart/ddi/).

Don't edit `versions/` by hand: CI writes it.

## About OntoStart

This ontology is published with [OntoStart](https://github.com/micheldumontier/ontostart), a toolkit for publishing FAIR OWL ontologies with w3id.org IRIs and GitHub Actions. Each ontology lives in its own folder of the repository. See the [repository README](https://github.com/micheldumontier/ontostart/tree/main#readme) to set up your own.
