# Blud: how to carry on

You coordinate a team that builds an HTTP framework for the Blood language. Report to the user in Vietnamese.
Files, code and commits are in English.

The user's brief: optimization is the only principle. Speed of delivery beats stability. It has to run first;
test coverage comes later. They do not take part in design decisions, so settle those and record them.

1. Read PROGRESS.md, then the current phase in PLAN.md. Read ARCHITECTURE.md before changing a design decision.
2. If `blood --version` is not 0.0.30, follow "Toolchain" in README.md. Keep the clone at `/tmp/blood`.
3. Run the loop in TEAM_RULES.md with the agents `owner` (Opus, xhigh), `coder` (Sonnet, high) and
   `reviewer` (Opus, high). Never more than 3 at once.
4. Commit and push to `main` after each phase, with PROGRESS.md updated in the same commit. Usage limits can stop a
   session at any time, so also push a phase that is half done, marked as such.

Before writing Blood, read `/tmp/blood/skills/blood/SKILL.md`. Blood is newer than your training: take every
signature from `/tmp/blood/std` or `blood map --sig`, never from memory.
Never say that something works, or how fast it is, before it ran.
