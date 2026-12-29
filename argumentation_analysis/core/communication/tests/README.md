# `core/communication/tests/` — suite de tests in-source du package communication

## Rôle et frontière

Suite de tests **colocée** (unittest.TestCase, français) du package `core/communication` : 29 tests dans 3 fichiers — sérialisation des messages, filtres/exceptions des canaux, intégration multi-threads réelle.

N'est **pas** la suite exécutée par le dépôt : `pytest.ini:2` (`testpaths = tests`) fait que `pytest` nu **ne collecte jamais ce répertoire** (invocation explicite du chemin obligatoire). Le jumeau collecté vit sous `tests/unit/argumentation_analysis/core/communication/` (réécritures pytest) et `tests/unit/argumentation_analysis/test_communication_integration.py` (méthodes différentes — c'est ce dernier que `pytest.ini` cite en commentaire).

## Composants publics

| Fichier | Contenu |
|---|---|
| `test_message.py` | 15 tests — enums, `to_dict`/`from_dict`, `is_response_to`, `create_response`/`create_acknowledgement`, 4 sous-classes de `Message` |
| `test_channel_interface.py` | 10 tests — `MockChannel` (implémentation concrète de test), filtres `matches_filter` (type/émetteur/priorité/niveau/contenu), hiérarchie des 5 exceptions |
| `test_communication_integration.py` | 4 tests avec **threads réels** (`import threading` :2, :110-112) sur `MessageMiddleware` + `HierarchicalChannel` réels : requête-réponse, multi-messages, timeout, concurrence 3×3 |

## Points d'entrée valides

Aucun importeur (grep `communication.tests` : 0 match). Seule entrée = invocation explicite :

```bash
conda run -n projet-is-roo-new --no-capture-output pytest argumentation_analysis/core/communication/tests -v
```

## Amont / aval

Amont : les modules du package parent (`message`, `channel_interface`, `middleware`, `hierarchical_channel`). Aval : rien (package terminal, non collecté).

## Statut d'intégration

**résiduel** — doublon pré-migration, partiellement supérieuré par `tests/unit/` (le jumeau collecté de `test_channel_interface` compte ~50 tests contre 10 ici). L'audit de tests le qualifie d'« artefact de la période pré-migration vers `tests/unit/` » (`docs/reports/test_audit/B-05_core_services.md:268`, avec recommandation d'archivage).

**Défaut historique corrigé par #2178** : `InformationMessage` utilisait `DATA_DIR`, un `pathlib.Path`, comme clé du contenu ; cela empêchait sa sérialisation JSON et faisait échouer les lecteurs de `content["data"]`. Il utilise désormais la chaîne `"data"`. `TestInformationMessage.test_init` dans le test in-source vérifie cette clé ; le jumeau collecté porte aussi `TestInformationMessage.test_payload_key_is_serializable`.

## Artefacts et lecteurs

Aucun fichier écrit ; sortie console (`logging.basicConfig` dans le test d'intégration).

## Tests représentatifs

La commande ci-dessus (Points d'entrée). État non garanti : non exécuté par CI, peut rougir silencieusement.

## Frères et parent

Parent : [`../README.md`](../README.md) — documente le package communication (canaux, adaptateurs). Le grand-parent [`core/README.md`](../../README.md) existe.

## Limites connues

- Couverture limitée à 3 modules du package (pas de middleware/pub-sub/adapters in-source — le jumeau `tests/unit/` les couvre) ;
- ancien défaut de clé `DATA_DIR` corrigé par #2178 et couvert par le test collecté de sérialisation ;
- tests à threads réels sensibles au timeout global 900 s ;
- imports morts (`OperationalAdapter` utilisé seulement en commentaire ; `json`, `patch` jamais utilisés).
