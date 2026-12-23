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

Geprüfte Ausnahmen stehen an der betroffenen Zeile mit Begründung: `# noqa: S310 - feste URL` oder `# zizmor: ignore[regel] Grund`. Lücken ohne verfügbare Korrektur kommen mit Kennung in `ignore-vulns`, dazu ein Eintrag in `docs/security/risks.md` des Projekts.

## Versionen anheben

Dependabot hebt Actions und die Aufrufe in den Projekten an. Die Versionen von Betterleaks, zizmor, Ruff und pip-audit stehen oben in `security.yml`.
