from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import col, select

from app.api.deps import (
    AdminActor,
    AdminUser,
    AgentTokenDep,
    CurrentUser,
    FeatureGate,
    HumanOnly,
    Impersonator,
    SessionDep,
    TokenScopeDep,
)
from app.core.security import create_access_token, hash_password, verify_password
from app.models.base import UserRole
from app.models.user import User
from app.schemas.auth import (
    AgentToken,
    AgentTokenInfo,
    AgentTokenRequest,
    MyPreferences,
    PasswordChange,
    PasswordReset,
    SessionInfo,
    Token,
    UserCreate,
    UserRead,
    UserUpdate,
)
from app.services.agent_tokens import (
    AgentTokenError,
    list_agent_tokens,
    mint_agent_token,
    revoke_agent_token,
    scope_of,
)

router = APIRouter()


@router.post("/login", response_model=Token)
async def login(
    session: SessionDep, form: Annotated[OAuth2PasswordRequestForm, Depends()]
) -> Token:
    result = await session.execute(select(User).where(User.email == form.username))
    user = result.scalar_one_or_none()
    # Verify the password before the is_active check so a deactivated account gets the *same* 401
    # as a bad password (no "the account exists but is disabled" side-channel).
    if (
        user is None
        or not verify_password(form.password, user.hashed_password)
        or not user.is_active
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    return Token(access_token=create_access_token(user.email))


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser) -> User:
    return user


@router.get("/session", response_model=SessionInfo)
async def session_info(
    user: CurrentUser,
    impersonator: Impersonator,
    scope: TokenScopeDep,
    agent_token: AgentTokenDep,
) -> SessionInfo:
    """The effective user, plus the real admin when an admin is impersonating someone — drives the
    account switcher and the impersonation banner. Also reports the token's bounded-agency `scope`
    (§A6) so an agent session can see its own limits (proposals: stage yes, apply no)."""
    return SessionInfo(
        user=UserRead.model_validate(user),
        impersonator=UserRead.model_validate(impersonator) if impersonator is not None else None,
        scope=scope.value,
        agent_token=scope_of(agent_token) if agent_token is not None else None,
    )


@router.post("/impersonate/stop", response_model=Token)
async def stop_impersonating(actor: AdminActor, _: HumanOnly) -> Token:
    """Drop impersonation and return to the acting admin's own account."""
    return Token(access_token=create_access_token(actor.email))


@router.post("/impersonate/{user_id}", response_model=Token)
async def impersonate(
    session: SessionDep, actor: AdminActor, user_id: int, _: HumanOnly
) -> Token:
    """Admin-only: mint a token that acts **as** `user_id`. The acting admin rides along in the
    token's `act` claim, so they keep the power to switch again — to another user or back to
    themselves (selecting their own account drops impersonation). Status is never touched; this is
    a session-identity switch, not a data write."""
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if not target.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot switch to a deactivated user"
        )
    if target.id == actor.id:
        return Token(access_token=create_access_token(actor.email))
    return Token(access_token=create_access_token(target.email, actor=actor.email))


@router.post(
    "/agent-token", response_model=AgentToken, dependencies=[FeatureGate("ai.agent_tokens")]
)
async def issue_agent_token(
    session: SessionDep,
    user: CurrentUser,
    impersonator: Impersonator,
    _: HumanOnly,
    payload: AgentTokenRequest,
) -> AgentToken:
    """Mint a bounded **agent** token for the current user to hand to Claude — the MCP server reads
    it as `CANOPY_API_TOKEN` (see the Agent Setup tab). It acts as the issuer but is restricted from
    one-way-door / external-write actions (accepting a one-way-door decision, pushing to Jira,
    applying a scenario) — those stay human-gated; two-way-door actions run freely. Open to any
    signed-in user (the token only carries the issuer's own permissions); `HumanOnly` stops an agent
    token from minting another. Persisted so it appears in `GET /agent-tokens` and can be revoked.
    Default 7-day expiry (max 30). The `access_token` secret is returned **only** here.

    Never while impersonating (403 `impersonating`): an agent token carries no `act` claim, so
    it would read what is the person's alone — their personal docs and knowledge index — as
    them, with nothing to say an admin is acting."""
    if impersonator is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "impersonating",
                "message": "An agent token is not minted while you act as someone else: it "
                "would act as them with no trace of you. Switch back to yourself first.",
            },
        )
    try:
        return await mint_agent_token(
            session,
            user,
            label=payload.label,
            expires_minutes=payload.expires_minutes,
            roles=payload.roles,
            project_ids=payload.project_ids,
            max_active_claims=payload.max_active_claims,
        )
    except AgentTokenError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/agent-tokens", response_model=list[AgentTokenInfo])
async def list_my_agent_tokens(session: SessionDep, user: CurrentUser) -> list[AgentTokenInfo]:
    """The caller's minted agent tokens with expiry + status (active|expired|revoked) — metadata
    only; the secret is shown once at creation. Backs the Agent Setup tab's token list."""
    return await list_agent_tokens(session, user)


@router.delete("/agent-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_my_agent_token(
    session: SessionDep, user: CurrentUser, _: HumanOnly, token_id: int
) -> None:
    """Revoke one of the caller's own agent tokens — the JWT stops authenticating immediately
    (enforced in `get_current_user`). Human-only, so an agent token can't revoke tokens."""
    if not await revoke_agent_token(session, user, token_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(session: SessionDep, _: AdminUser, __: HumanOnly, payload: UserCreate) -> User:
    # Human-only: registering a user *sets an initial credential and grants a role* — the same
    # class of action as reset_password. An agent token (even an admin's) must not be able to
    # create/promote an account, which would otherwise escape bounded agency (§A6).
    existing = await session.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role,
        function=payload.function,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@router.get("/users", response_model=list[UserRead])
async def list_users(session: SessionDep, _: AdminActor) -> list[User]:
    # Actor-gated (not impersonated-user-gated) so the account switcher can list targets even
    # while the admin acts as a non-admin. Writes below stay on the impersonated identity.
    result = await session.execute(select(User).order_by(col(User.email)))
    return list(result.scalars().all())


async def _other_active_admins_exist(session: SessionDep, user: User) -> bool:
    result = await session.execute(
        select(User).where(
            User.role == UserRole.admin,
            col(User.is_active).is_(True),
            col(User.id) != user.id,
        )
    )
    return result.scalars().first() is not None


@router.patch("/users/{user_id}", response_model=UserRead)
async def update_user(
    session: SessionDep, admin: AdminUser, _h: HumanOnly, user_id: int, payload: UserUpdate
) -> User:
    # Human-only: this can change a user's role (e.g. promote to admin) or reactivate an
    # account — a credential/authority mutation an agent token must not perform (§A6).
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.id == admin.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="You can't deactivate yourself"
        )
    changes = payload.model_dump(exclude_unset=True)
    # Lockout guard: never leave the install with zero active admins.
    loses_admin = user.role == UserRole.admin and user.is_active and (
        changes.get("role", user.role) != UserRole.admin
        or changes.get("is_active", user.is_active) is False
    )
    if loses_admin and not await _other_active_admins_exist(session, user):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This is the last active admin; promote another admin first",
        )
    for field, value in changes.items():
        setattr(user, field, value)
    await session.commit()
    await session.refresh(user)
    return user


@router.post("/users/{user_id}/password", response_model=UserRead)
async def reset_password(
    session: SessionDep, _: AdminUser, __: HumanOnly, user_id: int, payload: PasswordReset
) -> User:
    """Admin sets a new (temporary) password for a user — the recovery path when someone is
    locked out. Human-only: an agent token must not be able to rotate credentials."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.hashed_password = hash_password(payload.new_password)
    await session.commit()
    await session.refresh(user)
    return user


@router.patch("/me/preferences", response_model=UserRead)
async def update_my_preferences(
    session: SessionDep, user: CurrentUser, payload: MyPreferences
) -> User:
    """A signed-in user sets their own preferences — today, where frozen copies of approved
    design docs go (`repo` or `drive`); each freeze can still choose the other."""
    changes = payload.model_dump(exclude_unset=True)
    if "doc_snapshot_store" in changes:
        store = changes["doc_snapshot_store"]
        user.doc_snapshot_store = store.value if store is not None else None
    await session.commit()
    await session.refresh(user)
    return user


@router.post("/me/password", response_model=UserRead)
async def change_password(
    session: SessionDep, user: CurrentUser, _: HumanOnly, payload: PasswordChange
) -> User:
    """A signed-in user rotates their own password (e.g. after an admin-issued temporary one)."""
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect"
        )
    user.hashed_password = hash_password(payload.new_password)
    await session.commit()
    await session.refresh(user)
    return user
