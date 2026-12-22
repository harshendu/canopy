"""Importing this package registers every table on SQLModel.metadata."""

from app.models import _dialects  # noqa: F401  (registers cross-dialect DDL compiler hooks)
from app.models.activity import ActivityEvent
from app.models.agent_token import AgentTokenRecord
from app.models.architecture import (
    ADRComment,
    ADRComponentLink,
    ADRFitnessFunction,
    ADRStakeholder,
    ArchitectureComponent,
    ArchitectureDecision,
    ComponentCodeBinding,
    ComponentLink,
    DriftEvent,
    DriftScan,
    DriftSuppression,
    TaskComponentLink,
)
from app.models.client_ref import ClientRef
from app.models.doc import DocKindDef, DocLink, DocReference, DocRevision
from app.models.draft import DraftDependency, DraftPlan, DraftTask
from app.models.feature import FeatureFlag
from app.models.gate import Gate
from app.models.integration import (
    Connection,
    EngineerIdentity,
    ExternalRef,
    IntegrationSetting,
    PullRequest,
    TrackerBinding,
    UserConnection,
)
from app.models.leadership import InitiativeLead, LeadershipNote
from app.models.learning import (
    DevProfile,
    KnowledgeComponentLink,
    KnowledgeEntry,
    KnowledgeShare,
    ProjectRepository,
    SuiteLink,
)
from app.models.lifecycle import FeatureStageEvent, ProductFeature
from app.models.notify import OutboundWebhook, OutboxMessage
from app.models.org import Pod, Team, TeamMember
from app.models.outcome import Outcome
from app.models.policy import DeliveryRule, StagePolicy
from app.models.project import (
    Baseline,
    Blocker,
    Dependency,
    Holiday,
    Initiative,
    Milestone,
    Project,
    RiskMitigation,
    RiskSnapshot,
    Task,
    TaskStatusHistory,
)
from app.models.proposal import Proposal, ProposalItem
from app.models.retro import Retrospective, RetrospectiveComment
from app.models.risk_register import RiskItem
from app.models.scenario import (
    Scenario,
    ScenarioAllocation,
    ScenarioAvailability,
    ScenarioDependency,
    ScenarioMilestone,
    ScenarioProject,
    ScenarioTask,
)
from app.models.spec import CriterionEvent, Spec, SpecCriterion, SpecStory
from app.models.sprint import Sprint, TaskSprintHistory
from app.models.team import Allocation, Engineer, EngineerAvailability, Role
from app.models.user import User
from app.models.work import TaskArtifact, WorkClaim, WorkEvent
from app.models.workflow import Workflow, WorkflowStatus

__all__ = [
    "ADRComment",
    "ADRComponentLink",
    "ADRFitnessFunction",
    "ADRStakeholder",
    "ActivityEvent",
    "AgentTokenRecord",
    "Allocation",
    "ArchitectureComponent",
    "ArchitectureDecision",
    "Baseline",
    "Blocker",
    "ClientRef",
    "ComponentCodeBinding",
    "ComponentLink",
    "Connection",
    "CriterionEvent",
    "DeliveryRule",
    "Dependency",
    "DevProfile",
    "DocKindDef",
    "DocLink",
    "DocReference",
    "DocRevision",
    "DraftDependency",
    "DraftPlan",
    "DraftTask",
    "DriftEvent",
    "DriftScan",
    "DriftSuppression",
    "Engineer",
    "EngineerAvailability",
    "EngineerIdentity",
    "ExternalRef",
    "FeatureFlag",
    "FeatureStageEvent",
    "Gate",
    "Holiday",
    "Initiative",
    "InitiativeLead",
    "IntegrationSetting",
    "KnowledgeComponentLink",
    "KnowledgeEntry",
    "KnowledgeShare",
    "LeadershipNote",
    "Milestone",
    "OutboundWebhook",
    "OutboxMessage",
    "Outcome",
    "Pod",
    "ProductFeature",
    "Project",
    "ProjectRepository",
    "Proposal",
    "ProposalItem",
    "PullRequest",
    "Retrospective",
    "RetrospectiveComment",
    "RiskItem",
    "RiskMitigation",
    "RiskSnapshot",
    "Role",
    "Scenario",
    "ScenarioAllocation",
    "ScenarioAvailability",
    "ScenarioDependency",
    "ScenarioMilestone",
    "ScenarioProject",
    "ScenarioTask",
    "Spec",
    "SpecCriterion",
    "SpecStory",
    "Sprint",
    "StagePolicy",
    "SuiteLink",
    "Task",
    "TaskArtifact",
    "TaskComponentLink",
    "TaskSprintHistory",
    "TaskStatusHistory",
    "Team",
    "TeamMember",
    "TrackerBinding",
    "User",
    "UserConnection",
    "WorkClaim",
    "WorkEvent",
    "Workflow",
    "WorkflowStatus",
]
