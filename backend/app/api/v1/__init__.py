from fastapi import APIRouter

from app.api.deps import FeatureGate
from app.api.v1 import (
    activity,
    admin_demo,
    admin_features,
    admin_integrations,
    architecture,
    auth,
    blockers,
    connectors,
    decisions,
    delivery,
    dependencies,
    docs,
    drafts,
    drift,
    events,
    exports,
    features,
    gantt,
    gates,
    initiatives,
    knowledge,
    leadership,
    learning_suite,
    lifecycle,
    me,
    meta,
    milestones,
    outbound,
    outcomes,
    policies,
    projects,
    proposals,
    repositories,
    retros,
    risk,
    risk_register,
    rules,
    scenarios,
    specs,
    sprints,
    tasks,
    team,
    teams,
    tracker_links,
    tracking,
    work,
    workflows,
)

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(me.router, prefix="/me", tags=["me"])
api_router.include_router(features.router, prefix="/features", tags=["features"])
api_router.include_router(meta.router, prefix="/meta", tags=["meta"])
api_router.include_router(
    initiatives.router,
    prefix="/initiatives",
    tags=["initiatives"],
    dependencies=[FeatureGate("portfolio.initiatives")],
)
api_router.include_router(projects.router, prefix="/projects", tags=["projects"])
api_router.include_router(milestones.router, prefix="/milestones", tags=["milestones"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(dependencies.router, prefix="/dependencies", tags=["dependencies"])
api_router.include_router(team.router, prefix="/team", tags=["team"])
api_router.include_router(teams.router, prefix="/teams", tags=["teams"])
# Board workflows are core (every native project has one; status changes are gated per move).
api_router.include_router(workflows.router, tags=["workflows"])
# A project's tracking mode is core to read; changing it (and syncing) is gated per endpoint.
api_router.include_router(tracking.router, tags=["tracking"])
# A team's delivery settings are core; its board is gated per endpoint (tracking.board).
api_router.include_router(sprints.delivery_router, tags=["sprints"])
api_router.include_router(
    sprints.router, tags=["sprints"], dependencies=[FeatureGate("tracking.sprints")]
)
api_router.include_router(
    architecture.router,
    prefix="/architecture",
    tags=["architecture"],
    dependencies=[FeatureGate("architecture")],
)
api_router.include_router(
    decisions.router,
    prefix="/decisions",
    tags=["decisions"],
    dependencies=[FeatureGate("architecture")],
)
api_router.include_router(
    connectors.router,
    prefix="/connectors",
    tags=["connectors"],
    dependencies=[FeatureGate("integrations")],
)
api_router.include_router(
    tracker_links.router, tags=["tracker-links"], dependencies=[FeatureGate("integrations")]
)
api_router.include_router(
    docs.router, tags=["docs"], dependencies=[FeatureGate("governance.docs")]
)
api_router.include_router(
    specs.router, tags=["specs"], dependencies=[FeatureGate("governance.specs")]
)
api_router.include_router(
    delivery.router, tags=["delivery"], dependencies=[FeatureGate("tracking.delivery")]
)
api_router.include_router(
    outcomes.router, tags=["outcomes"], dependencies=[FeatureGate("portfolio.outcomes")]
)
api_router.include_router(
    leadership.router,
    prefix="/leadership",
    tags=["leadership"],
    dependencies=[FeatureGate("portfolio.leadership")],
)
api_router.include_router(
    proposals.router,
    prefix="/proposals",
    tags=["proposals"],
    dependencies=[FeatureGate("ai.proposals")],
)
# The agent work queue and its gates (docs/AGENT_EXECUTION.md). Paths span /work, /gates and
# task/project sub-resources, so these routers carry no prefix.
api_router.include_router(work.router, tags=["work"], dependencies=[FeatureGate("ai.work_queue")])
api_router.include_router(
    gates.router, tags=["gates"], dependencies=[FeatureGate("ai.work_queue")]
)
# Stage policy + delivery rules (docs/AGENT_EXECUTION.md §9, §10): the policies of a workflow's
# columns (and the agentic-delivery template), and team / project working agreements.
api_router.include_router(
    policies.router, tags=["policies"], dependencies=[FeatureGate("ai.stage_policy")]
)
api_router.include_router(
    rules.router, tags=["rules"], dependencies=[FeatureGate("ai.stage_policy")]
)
# Outbound webhooks + gate notifications (docs/AGENT_EXECUTION.md §15, Phase 3).
api_router.include_router(
    outbound.router, tags=["outbound"], dependencies=[FeatureGate("integrations.outbound")]
)
# The learning-suite link, its handshake and development profiles (docs/LEARNING_SUITE.md §2,
# §3): off, a session reads canopy as standalone. The repository map (§2.3) is core: the work
# queue reads it in either mode.
api_router.include_router(
    learning_suite.router,
    tags=["learning-suite"],
    dependencies=[FeatureGate("integrations.learning_suite")],
)
api_router.include_router(repositories.router, tags=["repositories"])
# The knowledge index (docs/LEARNING_SUITE.md §7): the suite's house rules, decision checks,
# components' profiles, lessons and run recipes, as titles and links. Its routes also need the
# link connected (409 `learning_suite_off`).
api_router.include_router(
    knowledge.router,
    tags=["knowledge"],
    dependencies=[FeatureGate("governance.docs"), FeatureGate("integrations.learning_suite")],
)
# The feature lifecycle: features, their exit checks, board and cockpit (docs/LEARNING_SUITE.md
# §4); a feature's profile is with the other profiles in `learning_suite`.
api_router.include_router(
    lifecycle.router, tags=["lifecycle"], dependencies=[FeatureGate("planning.lifecycle")]
)
api_router.include_router(events.router, prefix="/events", tags=["events"])
api_router.include_router(gantt.router, tags=["gantt"])
api_router.include_router(
    drafts.router, tags=["drafts"], dependencies=[FeatureGate("planning.draft_plans")]
)
api_router.include_router(
    exports.router, tags=["exports"], dependencies=[FeatureGate("reporting.exports")]
)
api_router.include_router(
    risk.router, tags=["risk"], dependencies=[FeatureGate("governance.risk")]
)
api_router.include_router(
    risk_register.router,
    tags=["risk-register"],
    dependencies=[FeatureGate("governance.risk")],
)
api_router.include_router(
    drift.router, tags=["drift"], dependencies=[FeatureGate("architecture.drift")]
)
api_router.include_router(
    retros.router, tags=["retros"], dependencies=[FeatureGate("governance.retros")]
)
api_router.include_router(activity.router, tags=["activity"])
api_router.include_router(
    blockers.router, tags=["blockers"], dependencies=[FeatureGate("tracking.blockers")]
)
api_router.include_router(
    scenarios.router, tags=["scenarios"], dependencies=[FeatureGate("planning.scenarios")]
)
api_router.include_router(admin_integrations.router, prefix="/admin", tags=["admin"])
api_router.include_router(admin_features.router, prefix="/admin", tags=["admin"])
api_router.include_router(admin_demo.router, prefix="/admin", tags=["admin"])
