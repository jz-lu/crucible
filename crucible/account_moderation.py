"""Shared internal account flags and admin-only account controls."""
import hashlib
import json
from uuid import UUID, uuid4

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String, Text, func, or_, select
from sqlalchemy.orm import Mapped, aliased, mapped_column

from . import beta_access as beta
from .db import Base, User
from . import unfinished_registration
from .account_identity import DELETED_PREFIX, display_handle


class AccountModerationEvent(Base):
    __tablename__ = 'account_moderation_events'
    __table_args__ = (
        CheckConstraint("action IN ('flag','clear_flag','suspend','restore')", name='ck_account_moderation_action'),
        Index('ix_account_moderation_user_created', 'user_id', 'created_at', 'id'),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    actor_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    action: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)
    request_sha256: Mapped[str] = mapped_column(String(64))


class ModerationInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    request_id: UUID
    action: str = Field(pattern=r'^(flag|clear_flag|suspend|restore)$')
    note: str = Field(default='', max_length=4000, validate_default=True)

    @field_validator('note')
    @classmethod
    def required_reason(cls, value, info):
        if info.data.get('action') == 'suspend' and not value:
            raise ValueError('Add a note explaining this action.')
        return value


def can_moderate(settings, user):
    return beta.is_admin(settings,user)


def protected(settings, user):
    return bool(user and user.id in beta.reviewer_ids(settings))


def account_query():
    flag = aliased(AccountModerationEvent)
    flagger = aliased(User)
    latest = (select(AccountModerationEvent.id).where(AccountModerationEvent.user_id == User.id,
        AccountModerationEvent.action.in_(('flag','clear_flag')))
        .order_by(AccountModerationEvent.created_at.desc(),AccountModerationEvent.id.desc())
        .correlate(User).limit(1).scalar_subquery())
    query = (select(User,beta.AccountState,beta.BetaMembership,flag,flagger.handle).select_from(User)
        .outerjoin(beta.AccountState,beta.AccountState.user_id == User.id)
        .outerjoin(beta.BetaMembership,beta.BetaMembership.user_id == User.id)
        .outerjoin(flag,flag.id == latest).outerjoin(flagger,flagger.id == flag.actor_id)
        .where(User.id.not_in(unfinished_registration.discarded_ids()),
               ~User.handle.startswith(DELETED_PREFIX, autoescape=True)))
    return query,flag


def flagged_users(session,user_ids):
    """Return status only; private admin notes never enter reviewer projections."""
    if not user_ids:
        return set()
    query,flag = account_query()
    return set(session.scalars(query.with_only_columns(User.id).where(
        User.id.in_(user_ids),flag.action == 'flag')))


def next_event_time(session,user_id,now):
    # Both account controls and note-review flags hold the same User locks.
    last = session.scalar(select(func.max(AccountModerationEvent.created_at))
        .where(AccountModerationEvent.user_id == user_id))
    return max(now,last+0.000001) if last is not None else now


def record_publication_flag(session,event,reason,commitment):
    """Join the review's immutable audit to the shared, clearable flag status."""
    session.add(AccountModerationEvent(id=event.id,user_id=event.user_id,actor_id=event.actor_id,
        action='flag',note=reason or 'Flag recorded during publication review.',
        created_at=next_event_time(session,event.user_id,event.created_at),
        request_sha256=hashlib.sha256(json.dumps(['publication_author_flagged',event.id,commitment],
            separators=(',',':')).encode()).hexdigest()))


def record_review_flag(session, user_id, reviewer, now, *, kind, record_id, decision_id):
    """Internal flag, atomic with a negative decision; caller holds ordered User locks."""
    if user_id == reviewer.id:
        raise HTTPException(403, 'A reviewer cannot flag their own account.')
    labels={'scheme_proposal':'scheme proposal','research_proposal':'proposal',
            'bounty_proposal':'bounty proposal','bounty_solution':'bounty solution'}
    label=labels[kind]
    details={'kind':kind,'record_id':str(record_id),'decision_id':str(decision_id),'scope':'internal_review_moderation'}
    event=beta.AccessEvent(id=str(uuid4()),user_id=user_id,actor_id=reviewer.id,
        action='review_author_flagged',created_at=now,details=details)
    session.add(event)
    session.add(AccountModerationEvent(id=event.id,user_id=user_id,actor_id=reviewer.id,
        action='flag',note='Flag recorded during '+label+' review.',
        created_at=next_event_time(session,user_id,now),
        request_sha256=hashlib.sha256(json.dumps(details,sort_keys=True,separators=(',',':')).encode()).hexdigest()))


def account_data(row,settings,actor):
    user,state,membership,flag,flagger = row
    flagged = bool(flag and flag.action == 'flag')
    suspended = bool(state and state.suspended_at is not None)
    return {'id':user.id,'handle':user.handle,'created_at':user.created_at,
            'membership':membership.status if membership else 'pending','suspended':suspended,
            'reviewer':user.id in beta.reviewer_ids(settings),'admin':beta.is_admin(settings,user),
            'suspended_at':state.suspended_at if suspended else None,
            'suspension_note':state.reason if suspended else None,
            'flagged':flagged,'flag_note':flag.note if flagged else None,
            'flagged_by':display_handle(flagger) if flagged else None,'flagged_at':flag.created_at if flagged else None,
            'protected':protected(settings,user),'can_flag':actor.id != user.id,
            'can_delete':actor.id != user.id and not protected(settings,user),
            'can_discard_registration':False,
            'can_suspend':actor.id != user.id and not protected(settings,user)}


def register_routes(app,db,settings,clock,account_for,throttle):
    def reviewer(session,request,mutation=False):
        actor = account_for(request,session,mutation=mutation)
        beta.require_access(session,settings,actor,clock(),mutation=mutation)
        if not can_moderate(settings,actor):
            raise HTTPException(403,'Admin permission is required to manage accounts.')
        return actor

    def one(session,identifier,actor):
        query,_ = account_query()
        row = session.execute(query.where(User.id == identifier)).first()
        if row is None:
            raise HTTPException(404,'Account not found.')
        return account_data(row,settings,actor)

    unfinished_registration.register_route(app, db, settings, clock, reviewer, throttle)

    @app.get('/api/access/accounts')
    def accounts(request: Request, q: str = Query('',max_length=80),
                 status: str = Query('all',pattern=r'^(all|current|flagged|suspended|revoked)$'),
                 limit: int = Query(10,ge=1,le=100),offset: int = Query(0,ge=0)):
        with db.transaction() as session:
            actor = reviewer(session,request)
            query,flag = account_query()
            if q.strip():
                query = query.where(User.handle.contains(q.strip().lower(),autoescape=True))
            if status == 'current':
                query = query.where(or_(beta.BetaMembership.status.is_(None),beta.BetaMembership.status != 'revoked'))
            elif status == 'revoked':
                query = query.where(beta.BetaMembership.status == 'revoked')
            elif status == 'flagged':
                query = query.where(flag.action == 'flag')
            elif status == 'suspended':
                query = query.where(beta.AccountState.suspended_at.is_not(None))
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.execute(query.order_by(User.handle,User.id).offset(offset).limit(limit+1)).all()
            return {'accounts':[account_data(row,settings,actor) for row in rows[:limit]],
                    'next_offset':offset+limit if len(rows)>limit else None,'total':total}

    @app.get('/api/access/accounts/{user_id}')
    def account(user_id: str,request: Request,limit: int = Query(20,ge=1,le=100),offset: int = Query(0,ge=0)):
        with db.transaction() as session:
            actor = reviewer(session,request)
            value = one(session,user_id,actor)
            rows = session.execute(select(AccountModerationEvent,User.handle)
                .join(User,User.id == AccountModerationEvent.actor_id).where(AccountModerationEvent.user_id == user_id)
                .order_by(AccountModerationEvent.created_at.desc(),AccountModerationEvent.id.desc()).offset(offset).limit(limit+1)).all()
            return {'account':value,'history':[{'id':event.id,'action':event.action,'note':event.note,
                    'actor':display_handle(handle),'created_at':event.created_at} for event,handle in rows[:limit]],
                    'next_offset':offset+limit if len(rows)>limit else None}

    @app.post('/api/access/accounts/{user_id}/moderation')
    def moderate(user_id: str,body: ModerationInput,request: Request):
        with db.transaction() as session:
            actor_id = reviewer(session,request).id
        throttle(request,'account-moderation',100,3600,account_id=actor_id)
        digest = hashlib.sha256(json.dumps([user_id,body.action,body.note],separators=(',',':')).encode()).hexdigest()
        with db.transaction(write=True) as session:
            # Reciprocal reviewer actions take the same ordered User locks.
            for identifier in sorted({actor_id,user_id}):
                if beta.lock_user(session,identifier) is None:
                    raise HTTPException(404,'Account not found.')
            actor = reviewer(session,request,True)
            if actor.id != actor_id:
                raise HTTPException(403,'Your session changed. Refresh and try again.')
            old = session.get(AccountModerationEvent,str(body.request_id))
            if old:
                if old.actor_id != actor.id or old.request_sha256 != digest:
                    raise HTTPException(409,'This moderation request was already used with different terms.')
                return {'account':one(session,user_id,actor),'replayed':True}
            target = session.get(User,user_id)
            if actor.id == target.id:
                raise HTTPException(409,'You cannot moderate your own account here.')
            if body.action in {'suspend','restore'} and protected(settings,target):
                raise HTTPException(403,'Reviewer and administrator accounts are protected here. Contact an operator.')
            now = next_event_time(session,user_id,clock())
            if body.action in {'suspend','restore'}:
                beta.set_suspension(session,user_id,body.action == 'suspend',clock(),actor_id=actor.id,reason=body.note)
            session.add(AccountModerationEvent(id=str(body.request_id),user_id=user_id,actor_id=actor.id,
                action=body.action,note=body.note,created_at=now,request_sha256=digest))
            session.flush()
            return {'account':one(session,user_id,actor),'replayed':False}
