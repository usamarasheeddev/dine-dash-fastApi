from sqlalchemy import Column, Integer, String, Text, DateTime, JSON
from app.core.database import Base
from datetime import datetime

class SyncOutbox(Base):
    __tablename__ = "sync_outbox"

    id = Column(Integer, primary_key=True, index=True)
    endpoint = Column(String, nullable=False)
    method = Column(String, default="POST")
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    attempts = Column(Integer, default=0)
    last_attempt = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)
