"""Persistence helpers for audit log and memories."""
from __future__ import annotations

import datetime as dt
import json
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator, List

from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.future import select
from sqlalchemy.orm import sessionmaker

from .models import AuditEvent, MemoryItem, MemoryKind, StoreMemoryInput

metadata = MetaData()
Base = declarative_base(metadata=metadata)


class Memory(Base):
    __tablename__ = "memories"
    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False)
    key = Column(String, index=True, nullable=False)
    summary = Column(String, nullable=False)
    raw_json = Column(Text, nullable=False)
    tags = Column(JSON, default=list)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    last_used_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    ttl_days = Column(Integer, default=180, nullable=False)


class Audit(Base):
    __tablename__ = "audits"
    id = Column(String, primary_key=True)
    run_id = Column(String, index=True, nullable=False)
    user = Column(String, nullable=False)
    role = Column(String, nullable=False)
    step_id = Column(String)
    type = Column(String, nullable=False)
    payload_json = Column(Text, nullable=False)
    ts = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    sha_chain = Column(String, nullable=False)


class Run(Base):
    __tablename__ = "runs"
    id = Column(String, primary_key=True)
    user = Column(String, nullable=False)
    scope_json = Column(Text, nullable=False)
    status = Column(String, nullable=False)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


class Storage:
    def __init__(self, database_url: str) -> None:
        if database_url.startswith("postgresql+") and "+asyncpg" not in database_url:
            database_url = database_url.replace("postgresql+", "postgresql+asyncpg")
        self.engine: AsyncEngine = create_async_engine(database_url, future=True)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)

    async def init_models(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session:
            yield session

    async def add_memory(self, payload: StoreMemoryInput, summary: str) -> str:
        mem = Memory(
            id=f"m_{os.urandom(6).hex()}",
            kind=payload.kind.value,
            key=payload.key,
            summary=summary,
            raw_json=json.dumps(payload.payload),
            tags=list(payload.meta.get("tags", [])),
        )
        async with self.session() as session:
            session.add(mem)
            await session.commit()
        return mem.id

    async def list_memories(self, *, query: str, k: int) -> List[MemoryItem]:
        async with self.session() as session:
            stmt = select(Memory).where(Memory.key.ilike(f"%{query}%")).limit(k)
            results = (await session.execute(stmt)).scalars().all()
        items = [
            MemoryItem(id=row.id, kind=MemoryKind(row.kind), title=row.key, summary=row.summary)
            for row in results
        ]
        return items

    async def add_audit_event(self, event: AuditEvent) -> None:
        audit = Audit(
            id=event.id,
            run_id=event.run_id,
            user=event.user,
            role=event.role,
            step_id=event.step_id,
            type=event.type.value,
            payload_json=json.dumps(event.payload),
            ts=dt.datetime.utcfromtimestamp(event.ts),
            sha_chain=event.sha_chain,
        )
        async with self.session() as session:
            session.add(audit)
            await session.commit()

