"""Who is using the app. Until sign-in exists (the next step), the person is chosen by configuration: ALAKA_USER_EMAIL,
or the only user if there is exactly one. With several users and no choice made, nothing runs: guessing would show
someone the wrong person's money."""
import os

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alaka.core.models import User


class NoSuchUser(RuntimeError):
    pass


def get_by_email(db: Session, email: str) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if user is None:
        raise NoSuchUser(f"no user with email {email!r}")
    return user


def resolve_default(db: Session, email: str | None = None) -> User:
    email = email or os.environ.get("ALAKA_USER_EMAIL")
    if email:
        return get_by_email(db, email)
    users = db.scalars(select(User).order_by(User.id)).all()
    if len(users) == 1:
        return users[0]
    raise NoSuchUser("no user chosen: set ALAKA_USER_EMAIL" if users else "no users exist: run `alaka user add`")


def add(db: Session, email: str, name: str) -> User:
    user = User(email=email.strip().lower(), name=name.strip())
    db.add(user)
    db.flush()
    return user
