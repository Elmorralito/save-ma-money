# GitHub Copilot agent adapters

This directory mirrors the repo agent adapters and project skills for GitHub Copilot.
**Do not edit copies here** for anything that is symlinked to `.cursor/`.

## Adapter files

| Path        | Target                    |
| ----------- | ------------------------- |
| `AGENTS.md` | `../../.cursor/AGENTS.md` |
| `CLAUDE.md` | `../../.cursor/CLAUDE.md` |

**Canonical source:** [`.cursor/AGENTS.md`](../../.cursor/AGENTS.md) and [`.cursor/CLAUDE.md`](../../.cursor/CLAUDE.md).

## Skills

| Path under `.github/.agents/skills/`                        | Kind    | Notes                                                           |
| ----------------------------------------------------------- | ------- | --------------------------------------------------------------- |
| `create-issue` → `../../../.cursor/skills/create-issue`     | Symlink | File GitHub issues (`/create-issue`)                            |
| `plan-issue` → `../../../.cursor/skills/plan-issue`         | Symlink | Plan existing child vs epic (`/plan-issue`)                     |
| `pr-description` → `../../../.cursor/skills/pr-description` | Symlink | PR body drafts                                                  |
| `supabase/`                                                 | Copy    | Vendor skill from `supabase/agent-skills` (changelog **0.1.9**) |
| `supabase-postgres-best-practices/`                         | Copy    | Vendor skill from `supabase/agent-skills` (changelog **1.6.0**) |

**Canonical source for the three project skills:** [`.cursor/skills/`](../../.cursor/skills/). Edit only there.

The same Supabase skills are also installed under [`.agents/skills/`](../../.agents/skills/) (gitignored local copies; hashes in gitignored `skills-lock.json`). Refresh with `npx skills update supabase supabase-postgres-best-practices -p -y`, then copy those two directories here. Leave the installed files as the package ships them. Upstream `SKILL.md` `metadata.version` can lag the changelog tags.

Skills are **independent** — do not chain `/create-issue` and `/plan-issue`.

**Cursor:** Code-style rules live in `.cursor/rules/gen-custom/`. Skill index: [`.cursor/README.md`](../../.cursor/README.md) and [`.cursor/AGENTS.md`](../../.cursor/AGENTS.md).
