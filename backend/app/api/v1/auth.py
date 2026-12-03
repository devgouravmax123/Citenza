"""
Authentication REST API endpoints for user registration, login, logout, and identity inspection.
Path prefix: /api/v1/auth
"""
import logging
from time import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy import func

from app.core.config import Settings, get_settings
from app.core.auth import hash_password, verify_password, create_access_token
from app.core.firebase import verify_firebase_id_token
from app.api.deps import get_db_session, get_current_user
from app.models.auth import FirebaseAccountDeletionModel, UserModel
from app.services.account_deletion import erase_account, finish_firebase_deletion, identity_cleanup_requested
from app.services.ingestion_dispatch import notify_ingestion
from app.schemas.auth import (
    AccountDeletionRequest,
    AccountDeletionResponse,
    UserSignupRequest,
    UserLoginRequest,
    UserResponse,
    TokenResponse,
    MessageResponse,
    LinkLegacyAccountRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
http_bearer_scheme = HTTPBearer(auto_error=False)


@router.post(
    "/signup",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def signup(
    payload: UserSignupRequest,
    db: Session = Depends(get_db_session),
) -> UserResponse:
    """
    Registers a new user account with normalized email and Argon2id password hashing.
    Enforces uniqueness against lower(email).
    """
    normalized_email = payload.email.strip().lower()

    # Pre-check for duplicate user to return clean client-facing conflict error
    existing = db.query(UserModel).filter(func.lower(UserModel.email) == normalized_email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email address already exists.",
        )

    hashed_pw = hash_password(payload.password)
    user = UserModel(
        email=normalized_email,
        hashed_password=hashed_pw,
        full_name=payload.full_name.strip() if payload.full_name else None,
        is_active=True,
    )

    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email address already exists.",
        )

    logger.info(f"User signed up successfully: {user.id}")
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate and receive bearer access token",
)
def login(
    payload: UserLoginRequest,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db_session),
) -> TokenResponse:
    """
    Authenticates user credentials against the stored Argon2id hash.
    Returns generic HTTP 401 for both non-existent emails and wrong passwords
    to prevent user enumeration.
    """
    normalized_email = payload.email.strip().lower()
    user = db.query(UserModel).filter(func.lower(UserModel.email) == normalized_email).first()

    # Generic failure response helper
    def _generic_failure():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user:
        # Perform dummy verification to mitigate timing attacks against non-existent accounts
        _ = verify_password(payload.password, "$argon2id$v=19$m=65536,t=3,p=4$dummy$dummy")
        _generic_failure()

    if not user.is_active:
        logger.warning(f"Login attempt on deactivated account: {user.id}")
        _generic_failure()

    if not verify_password(payload.password, user.hashed_password):
        logger.warning(f"Failed password verification for user: {user.id}")
        _generic_failure()

    access_token, expires_in_seconds = create_access_token(
        user_id=user.id,
        email=user.email,
        settings=settings,
    )

    logger.info(f"User authenticated successfully: {user.id}")
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in_seconds=expires_in_seconds,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Terminate session / logout",
)
def logout(
    current_user: UserModel = Depends(get_current_user),
) -> MessageResponse:
    """
    Terminates the client session.
    For stateless signed bearer tokens, the client discards the token.
    Returns standard confirmation response without exposing token or internal state.
    """
    logger.info(f"User logged out: {current_user.id}")
    return MessageResponse(message="Successfully logged out.")


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve current authenticated user identity",
)
def get_me(
    current_user: UserModel = Depends(get_current_user),
) -> UserResponse:
    """
    Returns the trusted identity of the currently authenticated user.
    Strictly protected by bearer token authentication.
    """
    return UserResponse.model_validate(current_user)


@router.delete(
    "/me",
    response_model=AccountDeletionResponse,
    summary="Permanently delete the signed-in account and its owned workspace data",
)
def delete_me(
    payload: AccountDeletionRequest,
    current_user: UserModel = Depends(get_current_user),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme),
    db: Session = Depends(get_db_session),
) -> AccountDeletionResponse:
    user = db.get(UserModel, current_user.id, populate_existing=True, with_for_update=True)
    if user is None or not user.is_active or credentials is None:
        raise HTTPException(status_code=401, detail="Sign in again to delete your account.")

    firebase_uid = user.firebase_uid
    if firebase_uid is not None:
        try:
            identity = verify_firebase_id_token(credentials.credentials.strip(), check_revoked=True)
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Confirm your password to delete your account.") from exc
        auth_time = identity.get("auth_time")
        if identity.get("uid") != firebase_uid or not isinstance(auth_time, (int, float)) or not (
            -30 <= time() - auth_time <= 300
        ):
            raise HTTPException(status_code=401, detail="Confirm your password to delete your account.")
    elif not payload.password or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect password. Try again.")

    try:
        cleanup_pending = erase_account(db, user)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Account deletion could not be committed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not delete your account. Try again.") from exc

    if cleanup_pending:
        notify_ingestion()
    identity_pending = False
    if firebase_uid is not None:
        try:
            identity_pending = not finish_firebase_deletion(db, firebase_uid)
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Firebase deletion receipt remains pending (%s)", type(exc).__name__)
            identity_pending = True
        if identity_pending:
            identity_cleanup_requested.set()
    return AccountDeletionResponse(cleanup_pending=cleanup_pending, identity_pending=identity_pending)


@router.post(
    "/link-legacy",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Safely link an existing password-based account to Firebase identity",
)
def link_legacy_account(
    payload: LinkLegacyAccountRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme),
    db: Session = Depends(get_db_session),
) -> UserResponse:
    """
    Explicit, cryptographically safe migration endpoint for legacy password-based accounts.
    Requires:
    1. Valid, verified Firebase ID token in Authorization header.
    2. Confirmation of the previous password for the legacy account.
    Upon successful password verification, sets firebase_uid on the legacy account,
    preserving all previous workspaces, documents, and query history.
    """
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase ID token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials.strip()
    try:
        decoded = verify_firebase_id_token(token, check_revoked=True)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid Firebase token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not decoded.get("email_verified"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required before linking existing account.",
        )

    firebase_uid = decoded["uid"]
    if db.get(FirebaseAccountDeletionModel, firebase_uid) is not None:
        raise HTTPException(status_code=401, detail="This account has been deleted.")
    email = (decoded.get("email") or "").strip().lower()

    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Firebase token has no associated email address.",
        )

    legacy_user = db.query(UserModel).filter(func.lower(UserModel.email) == email).first()
    if not legacy_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existing account found with this email address.",
        )

    if legacy_user.firebase_uid:
        if legacy_user.firebase_uid == firebase_uid:
            return UserResponse.model_validate(legacy_user)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account is already linked to a different Firebase identity.",
        )

    if not legacy_user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Account does not have a legacy password set.",
        )

    if not verify_password(payload.password, legacy_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password for existing account.",
        )

    legacy_user.firebase_uid = firebase_uid
    legacy_user.email_verified = True
    db.commit()
    db.refresh(legacy_user)

    logger.info(f"Legacy account {legacy_user.id} successfully linked to Firebase UID.")
    return UserResponse.model_validate(legacy_user)

