from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

url = settings.database_url
if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql+psycopg://", 1)
elif url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)

kwargs = {"pool_pre_ping": True, "pool_recycle": 300}
if url.startswith("sqlite"):
    kwargs = {"connect_args": {"check_same_thread": False}}

# pool_pre_ping: Neon pauses idle databases, so test connections before using them
engine = create_engine(url, **kwargs)

if url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")  # so ON DELETE CASCADE works in local tests
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
