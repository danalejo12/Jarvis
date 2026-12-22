# Phase 1 implementation plan

Scope: independent monorepo in velasoft/, no changes to JARVIS private state.
1. Django session authentication, seed eight staff identities, ownership isolation.
2. Persistent projects, tasks, validated transitions, dependencies, audit trail.
3. React executive dashboard, floor plan, team directory, projects/tasks, chat.
4. Real configurable provider via persisted worker queue; budgets, cancellation,
   errors and token usage. No executable tools in phase 1.
5. Windows/local and Docker/PostgreSQL installation, tests, build, security review.

Acceptance: unauthenticated access denied; login/create project/task survive restart;
eight staff have actual derived states; task completion requires evidence;
chat without credentials reports unavailable; worker records success/error from
real adapter (mocked only in automated tests); no fake sales or integrations.

User explicitly requested autonomous local construction. No publishing, external
messages, paid API calls, commits or pushes are part of this implementation run.
