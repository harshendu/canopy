from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, params, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.db import get_session
from app.core.security import (
    decode_access_token,
    decode_token_actor,
    decode_token_jti,
    decode_token_scope,
)
from app.models.agent_token import AgentTokenRecord
from app.models.base import TokenScope, UserRole
from app.models.team import Engineer
from app.models.user import User

# Roles that may write across planning/capacity/risk/architecture (admin always included).
PLANNER_ROLES = {UserRole.admin, UserRole.architect, UserRole.engineering_manager}

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_PREFIX}/auth/login")

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_current_user(
    session: SessionDep, token: Annotated[str, Depends(oauth2_scheme)]
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    email = decode_access_token(token)
    if not email:
        raise credentials_error
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise credentials_error
    # A persisted (revocable) token carries a `jti`; reject it once its record is revoked, and note
    # when it was last used (at most once a minute). Ordinary stateless tokens have no `jti` and
    # skip this entirely (no extra query). Lazy import avoids a deps↔services import cycle (same
    # pattern as require_feature).
    jti = decode_token_jti(token)
    if jti is not None:
        from app.services.agent_tokens import record_for_jti, touch_last_used

        record = await record_for_jti(session, jti)
        if record is not None and record.revoked_at is not None:
            raise credentials_error
        if record is not None:
            await touch_last_used(session, record)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_impersonator(
    session: SessionDep, token: Annotated[str, Depends(oauth2_scheme)]
) -> User | None:
    """The real admin behind an impersonation token (its `act` claim), or ``None`` for an ordinary
    session — drives the impersonation banner and the actor-gated account switcher."""
    actor_email = decode_token_actor(token)
    if not actor_email:
        return None
    result = await session.execute(select(User).where(User.email == actor_email))
    return result.scalar_one_or_none()


Impersonator = Annotated[User | None, Depends(get_impersonator)]


async def require_admin_actor(user: CurrentUser, impersonator: Impersonator) -> User:
    """The acting admin for account-switching: the impersonator when impersonating, else the
    current user. Gating on the actor (not the impersonated user) means an admin keeps the power
    to switch — to another user or back to themselves — even while acting as a non-admin."""
    actor = impersonator or user
    if not actor.is_active or actor.role != UserRole.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    return actor


AdminActor = Annotated[User, Depends(require_admin_actor)]


async def current_token_scope(token: Annotated[str, Depends(oauth2_scheme)]) -> TokenScope:
    """The bounded-agency scope of the caller's token."""
    return TokenScope.agent if decode_token_scope(token) == TokenScope.agent else TokenScope.full


TokenScopeDep = Annotated[TokenScope, Depends(current_token_scope)]


async def current_agent_token(
    session: SessionDep, token: Annotated[str, Depends(oauth2_scheme)]
) -> AgentTokenRecord | None:
    """The persisted record behind an agent token (its role / project scope and claim limit), or
    None for a person's own session. Authentication is `get_current_user`'s job; pair them."""
    if decode_token_scope(token) != TokenScope.agent:
        return None
    jti = decode_token_jti(token)
    if jti is None:
        return None
    from app.services.agent_tokens import record_for_jti

    return await record_for_jti(session, jti)


AgentTokenDep = Annotated[AgentTokenRecord | None, Depends(current_agent_token)]


HUMAN_ONLY_MESSAGE = (
    "This is a one-way-door or external-write action reserved for a human; the agent token is "
    "bounded to reversible (two-way-door) actions."
)
HUMAN_ONLY_WHAT_TO_DO = (
    "This is a person's act in canopy: tell the user what you would do and why, and they do it "
    "in canopy. Reversible (two-way-door) actions stay open to the agent token."
)


def human_only_refusal(what_to_do: str = HUMAN_ONLY_WHAT_TO_DO,
                       message: str = HUMAN_ONLY_MESSAGE) -> HTTPException:
    """The answer an agent token gets for a person's act: 403 `human_only`, with what to do
    instead (the shape every person's-judgment refusal has). Pure."""
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "human_only", "message": message, "what_to_do": what_to_do},
    )


def human_only(what_to_do: str = HUMAN_ONLY_WHAT_TO_DO,
               message: str = HUMAN_ONLY_MESSAGE) -> Callable[[TokenScope], Awaitable[None]]:
    """A dependency that refuses an agent token with 403 `human_only` and this `what_to_do`
    — for a route whose person's act has a way on of its own (a proposal is revised or
    withdrawn, a gate is asked)."""

    async def _require(scope: TokenScopeDep) -> None:
        if scope == TokenScope.agent:
            raise human_only_refusal(what_to_do, message)

    return _require


async def require_human(scope: TokenScopeDep) -> None:
    """Gate a one-way-door / external-write action: an `agent`-scoped token is rejected (these
    actions are reserved for a human) with 403 `human_only` and a `what_to_do`. Two-way-door
    actions stay open to agents."""
    if scope == TokenScope.agent:
        raise human_only_refusal()


HumanOnly = Annotated[None, Depends(require_human)]

PROPOSAL_REVIEW_WHAT_TO_DO = (
    "A proposal is reviewed, applied or rejected by a planner in canopy's Reviews queue. While it "
    "is open, a session may change it (revise_proposal) or withdraw it (withdraw_proposal): tell "
    "the user it is waiting for their review."
)
# A proposal's review, its apply and its reject: a person's, said with the way on.
ProposalReviewHuman = Annotated[None, Depends(human_only(
    PROPOSAL_REVIEW_WHAT_TO_DO,
    "A proposal's review, apply and reject are a person's, in canopy's Reviews queue."))]
GATE_WHAT_TO_DO = (
    "A gate is decided (or handed to someone else) by a person in canopy. Tell the user what it "
    "waits on; wait_for_gate waits for their answer, and ask_human puts a question to them."
)
GateHuman = Annotated[None, Depends(human_only(
    GATE_WHAT_TO_DO, "A gate's decision, and who decides it, are a person's."))]
RULE_WHAT_TO_DO = (
    "Delivery rules are written by people. Stage the rule with propose_changes (a `rule` item) "
    "for a planner to apply in canopy's Reviews queue."
)
RuleHuman = Annotated[None, Depends(human_only(
    RULE_WHAT_TO_DO, "A delivery rule is a person's to write."))]
DRAFT_FINALISE_WHAT_TO_DO = (
    "Finalising a draft plan turns it into work, and is a person's. Tell the user the plan is "
    "ready (get_draft_plan shows it); they finalise it in canopy."
)
DraftFinaliseHuman = Annotated[None, Depends(human_only(
    DRAFT_FINALISE_WHAT_TO_DO, "Finalising a draft plan is a person's."))]
DOC_APPROVAL_WHAT_TO_DO = (
    "A document's approval is a planner's. Ask for it with request_design_doc_review; the "
    "planner approves it in canopy."
)
DocApprovalHuman = Annotated[None, Depends(human_only(
    DOC_APPROVAL_WHAT_TO_DO, "A document's approval is a person's."))]


KNOWLEDGE_SHARE_WHAT_TO_DO = (
    "Sharing knowledge is a person's choice: they do it in canopy, on the project's Governance "
    "-> Knowledge tab (Share with everyone). Tell the user; the entries stay theirs until then."
)
ShareHuman = Annotated[None, Depends(human_only(KNOWLEDGE_SHARE_WHAT_TO_DO))]
KNOWLEDGE_STOP_WHAT_TO_DO = (
    "Stopping a share is a person's act: the person who shared, a planner of the project or an "
    "admin does it in canopy, on Governance -> Knowledge."
)
StopHuman = Annotated[None, Depends(human_only(KNOWLEDGE_STOP_WHAT_TO_DO))]


async def require_admin(user: CurrentUser) -> User:
    if user.role != UserRole.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


async def require_demo_mode() -> None:
    """Gate the destructive demo seed/reset actions: they only exist when ``DEMO_MODE`` is on
    (a local/dev-only flag), so they can never wipe a production database."""
    if not settings.DEMO_MODE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo mode is disabled (set DEMO_MODE=true to enable seed/reset).",
        )


DemoModeGuard = Annotated[None, Depends(require_demo_mode)]


def require_feature(key: str) -> Callable[[AsyncSession], Awaitable[None]]:
    """Dependency factory: reject the request (403) when the feature gate `key` is off.

    Attached per-router (see `app/api/v1/__init__.py`) or per-endpoint for sub-features that
    live inside a core router. The detail is machine-readable so clients (React, MCP) can
    distinguish "admin turned this off" from a permissions problem.
    """

    async def _dependency(session: SessionDep) -> None:
        from app.services.features import FEATURES_BY_KEY, feature_enabled

        if await feature_enabled(session, key):
            return
        feature = FEATURES_BY_KEY.get(key)
        label = feature.label if feature is not None else key
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "feature_disabled",
                "feature": key,
                "message": f"'{label}' is disabled by the administrator.",
            },
        )

    return _dependency


def FeatureGate(key: str) -> params.Depends:  # noqa: N802 - reads as a marker at call sites
    """`Depends(require_feature(key))`, for `dependencies=[...]` lists."""
    return params.Depends(dependency=require_feature(key))


def _effective_role(role: UserRole) -> UserRole:
    """Legacy `member` accounts predate the role split; treat them as `architect`."""
    return UserRole.architect if role == UserRole.member else role


def is_planner(user: User) -> bool:
    return _effective_role(user.role) in PLANNER_ROLES


def is_contributor(user: User) -> bool:
    """May write their own work (planners + engineers; not viewers) — `ContributorWriter`."""
    return _effective_role(user.role) in PLANNER_ROLES | {UserRole.engineer}


def require_roles(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    """Dependency factory: require the current user to hold one of `roles` (admin always
    allowed). `member` is treated as `architect` for back-compat. Reads stay open to any
    authenticated user — only mutating endpoints depend on these."""
    allowed = set(roles) | {UserRole.admin}

    async def _dependency(user: CurrentUser) -> User:
        if _effective_role(user.role) not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of: {', '.join(sorted(r.value for r in allowed))}",
            )
        return user

    return _dependency


async def current_engineer(session: AsyncSession, user: User) -> Engineer | None:
    """The Engineer record linked to this login, if any (see Engineer.user_id)."""
    result = await session.execute(select(Engineer).where(Engineer.user_id == user.id))
    return result.scalars().first()


# Write-access role groups, named for the v2 "Roles x flows" matrix. admin is always
# allowed (folded in by require_roles).
#   ArchitectWriter   — Project settings (B2/B4): admin, architect.
#   PlannerWriter     — Plan / Capacity / Risk / ADR transitions: + engineering_manager.
#   ContributorWriter — propose/comment ADRs, edit own work: + engineer (excludes viewer).
ArchitectWriter = Annotated[User, Depends(require_roles(UserRole.architect))]
PlannerWriter = Annotated[
    User, Depends(require_roles(UserRole.architect, UserRole.engineering_manager))
]
ContributorWriter = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.architect, UserRole.engineering_manager, UserRole.engineer
        )
    ),
]
