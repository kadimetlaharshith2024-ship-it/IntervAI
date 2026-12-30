from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core.database import get_db
from app.core.security import get_password_hash, verify_password, create_access_token
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AdminLoginRequest,
    AdminRegisterRequest,
    StudentProfileUpdateRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)

router = APIRouter()


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    request: UserRegisterRequest,
    db: Session = Depends(get_db)
):
    """
    Registers a new student user with email, full name, and password.
    Hashes the password securely and prevents duplicate email registrations.
    """
    normalized_email = request.email.strip().lower()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists."
        )

    password_hash = get_password_hash(request.password)
    user = User(
        email=normalized_email,
        full_name=request.full_name,
        password_hash=password_hash,
        role="student",
        profile_completed=False,
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists."
        )

    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
def login_user(
    request: UserLoginRequest,
    db: Session = Depends(get_db)
):
    """
    Authenticates a user with email and password and returns a signed JWT access token.
    """
    normalized_email = request.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(request.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        data={"sub": str(user.id), "email": user.email, "role": user.role}
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user)
    )


@router.post("/admin/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_admin(
    request: AdminRegisterRequest,
    db: Session = Depends(get_db)
):
    """Register a new admin account restricted to @admin.io email addresses."""
    normalized_email = request.email.strip().lower()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this admin email already exists."
        )

    password_hash = get_password_hash(request.password)
    admin_user = User(
        email=normalized_email,
        full_name=request.full_name,
        password_hash=password_hash,
        role="admin",
        profile_completed=True,
    )

    try:
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this admin email already exists."
        )

    return UserResponse.model_validate(admin_user)


@router.post("/admin/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
def login_admin(
    request: AdminLoginRequest,
    db: Session = Depends(get_db)
):
    """Authenticate an admin account (@admin.io only) and return a JWT with role=admin."""
    normalized_email = request.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(request.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect admin email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account does not have admin privileges.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        data={"sub": str(user.id), "email": user.email, "role": user.role}
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.get("/profile", response_model=UserResponse, status_code=status.HTTP_200_OK)
def get_student_profile(
    current_user: User = Depends(get_current_user)
):
    """Return the authenticated student's academic profile details."""
    return UserResponse.model_validate(current_user)


@router.put("/profile", response_model=UserResponse, status_code=status.HTTP_200_OK)
def update_student_profile(
    payload: StudentProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save Reg Number, CGPA, 10th %, 12th %, and active backlogs and mark onboarding complete."""
    current_user.reg_number = payload.reg_number
    current_user.cgpa = payload.cgpa
    current_user.tenth_percentage = payload.tenth_percentage
    current_user.twelfth_percentage = payload.twelfth_percentage
    current_user.active_backlogs = payload.active_backlogs
    current_user.profile_completed = True
    db.commit()
    db.refresh(current_user)
    return UserResponse.model_validate(current_user)


@router.get("/me", response_model=UserResponse, status_code=status.HTTP_200_OK)
def get_current_user_profile(
    current_user: User = Depends(get_current_user)
):
    """
    Returns the profile of the currently authenticated user.
    """
    return UserResponse.model_validate(current_user)
