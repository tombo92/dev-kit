# dev-kit

Gemeinsame CI-Bausteine für alle Projekte. Jeder Baustein existiert nur hier, die Projekte rufen ihn mit fester Commit-SHA auf.

Dieses Repo enthält keine Secrets und keine Projektdaten. Agents und Skills liegen in `ai-toolchain`.

## Security-Prüfung

```yaml
name: Security
on:
  pull_request:
  schedule:
    - cron: "23 4 * * 1"
permissions:
  contents: read
jobs:
  security:
    uses: tombo92/dev-kit/.github/workflows/security.yml@<SHA> # main
    with:
      python-paths: "app tools"
      requirements: "requirements.txt"
```

| Schritt | Werkzeug | Rot bei |
|---|---|---|
| Secrets in der ganzen Historie | Betterleaks | sicher erkanntem Secret (`--confidence=high`) |
| Unsichere Workflows | zizmor | Schweregrad hoch |
| Python-Code | Ruff, Regelgruppe `S` | jedem Fund |
| Python-Pakete | pip-audit | bekannter Lücke |

Private Repos mit eigenem Runner geben ihn mit `runner: ci-pi` an, dann kostet die Prüfung keine GitHub-Minuten. Öffentliche Repos lassen die Angabe weg: Fremde könnten sonst Code auf dem Runner ausführen.

Geprüfte Ausnahmen stehen an der betroffenen Zeile mit Begründung: `# noqa: S310 - feste URL` oder `# zizmor: ignore[regel] Grund`. Lücken ohne verfügbare Korrektur kommen mit Kennung in `ignore-vulns`, dazu ein Eintrag in `docs/security/risks.md` des Projekts. Fehlalarme von Betterleaks, die an keiner Zeile stehen können (Binärdateien, alte Commits), kommen als Fingerabdruck in `.github/betterleaks-ignore`. Den Wert vorher selbst ansehen.

## Automerge

`uses: tombo92/dev-kit/actions/automerge@<SHA>` ersetzt die Skriptkopie in den Projekten. Auslöser, Rechte und Label-Bedingung bleiben im Workflow des Projekts. Die Regeln stehen in Homeserver ADR-039 und im Kopf von `automerge.py`.

## Bausteine für Godot-Spiele

| Action | Zweck |
|---|---|
| `actions/setup-godot` | Lädt Godot, prüft die SHA-512-Summe, nutzt den Cache. Auf ARM-Runnern zusätzlich `sha512-arm64` angeben. Ausgabe `godot` ist der Pfad. |
| `actions/godot-resources` | Lädt jede Szene, Ressource und jedes Skript und prüft alle `res://`-Pfade. Vorher `--import` laufen lassen. |
| `actions/release-version` | Bestimmt die nächste Version und schreibt `VERSION`. Braucht `fetch-depth: 0`. |

Die Summe steht in `SHA512-SUMS.txt` beim Godot-Release. Die Web-Vorlagen der Engine bleiben in den Spielen, weil jedes Spiel seine eigene Auswahl baut.

## Versionen anheben

Dependabot hebt Actions und die Aufrufe in den Projekten an. Die Versionen von Betterleaks, zizmor, Ruff und pip-audit stehen oben in `security.yml`.
