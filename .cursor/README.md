# Cursor project config

Agent operational instructions are **canonical in this directory**.

| Path                                               | Role                                                                                          |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `AGENTS.md`                                        | Operational guide — build, test, API status, CI                                               |
| `CLAUDE.md`                                        | Thin Claude Code adapter → `AGENTS.md`                                                        |
| `rules/gen-custom/*.mdc`                           | Always-applied / glob code-style and conventions                                              |
| `skills/create-issue/`                             | `/create-issue` — file GitHub issues from ISSUE_TEMPLATE (isolated)                           |
| `skills/plan-issue/`                               | `/plan-issue` — plan existing child vs epic; Architect → PM/BA → SME (isolated)               |
| `skills/pr-description/`                           | PR body drafts from [`.github/PULL_REQUEST_TEMPLATE.md`](../.github/PULL_REQUEST_TEMPLATE.md) |
| `.agents/skills/supabase/`                         | Vendor skill **0.1.9** from `supabase/agent-skills` — Auth, CLI, MCP, schema, debugging       |
| `.agents/skills/supabase-postgres-best-practices/` | Vendor skill **1.6.0** — Postgres schema, SQL, RLS, migrations, performance                   |

**Strata / Codex entry point:** [`.agents/AGENTS.md`](../.agents/AGENTS.md) and [`.agents/CLAUDE.md`](../.agents/CLAUDE.md) symlink here. Repo skills are symlinked at [`.agents/skills/{create,plan,pr}-*`](../.agents/skills/) and [`.github/.agents/skills/{create,plan,pr}-*`](../.github/.agents/skills/) → `.cursor/skills/` (see [`.agents/README.md`](../.agents/README.md)). The two Supabase skills are local installs under those same `skills/` directories (gitignored under `.agents/skills/`; copied under `.github/.agents/skills/`). Refresh with `npx skills update supabase supabase-postgres-best-practices -p -y`, then copy the two directories into `.github/.agents/skills/`. `strata_check.sh` validates adapter paths. Edit repo skill bodies in **`.cursor/skills/`** only.

- **MCP servers:** `mcp.json` when present (validated by `mcp-config-validate` pre-commit)
- **Strata memory:** [`.strata/`](../.strata/) — see `AGENTS.md` and [`.strata/MANIFEST.md`](../.strata/MANIFEST.md)
