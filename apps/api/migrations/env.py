import os
from alembic import context
from sqlalchemy import create_engine
from farewander.storage import Base

engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///./farewander.db"))
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
