"""Per-user data isolation, enforced below the application code.

Every ORM session carries the id of the person it acts for (`session.info["owner_id"]`). Two hooks on the Session class
then make that binding impossible to forget:

* every SELECT / UPDATE / DELETE that touches an owned table gets `WHERE owner_id = <that person>` added;
* every new row is stamped with that owner, and a write that would create or change a row for someone else is refused.

A session with no owner that touches an owned table raises ScopeError instead of quietly returning everyone's rows
(fail closed). Core-level SQL (`text(...)`, `Table` objects) is not covered: only the admin tools in copydb/backup use
it, and they work on whole databases by design. This is the application layer; Postgres row-level security is the
planned second layer.
"""
from functools import lru_cache

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.sql.util import find_tables

from alaka.core.models import Base, OwnedMixin


class ScopeError(RuntimeError):
    """A query or write was attempted without a user, or across users."""


@lru_cache
def owned_tables() -> frozenset[str]:
    return frozenset(m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, OwnedMixin))


def touches_owned_data(statement) -> bool:
    """By the tables the statement reads or writes, not by its ORM entities: `select(func.count()).select_from(Model)`
    names no entity at all, and trusting entities there once let a count span every user."""
    names = {getattr(t, "name", None) for t in find_tables(
        statement, include_aliases=True, include_crud=True, check_columns=True)}
    return bool(names & owned_tables())


def bind(db: Session, owner_id: int) -> Session:
    db.info["owner_id"] = owner_id
    return db


def owner_of(db: Session) -> int:
    oid = db.info.get("owner_id")
    if oid is None:
        raise ScopeError("this session has no user")
    return oid


@event.listens_for(Session, "do_orm_execute")
def _scope_statements(state) -> None:
    if state.is_column_load or not (state.is_select or state.is_update or state.is_delete):
        return
    if not touches_owned_data(state.statement):
        return
    oid = state.session.info.get("owner_id")
    if oid is None:
        raise ScopeError("query on user data without a user")
    state.statement = state.statement.options(
        with_loader_criteria(OwnedMixin, lambda cls: cls.owner_id == oid, include_aliases=True))


@event.listens_for(Session, "before_flush")
def _stamp_and_guard_writes(session: Session, flush_context, instances) -> None:
    oid = session.info.get("owner_id")
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if not isinstance(obj, OwnedMixin):
            continue
        if oid is None:
            raise ScopeError("write to user data without a user")
        if obj.owner_id is None:
            obj.owner_id = oid
        elif obj.owner_id != oid:
            raise ScopeError("write across users")
