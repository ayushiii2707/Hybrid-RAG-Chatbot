from alembic import context
from sqlalchemy import text

from app.config import get_settings
from app.db.models import Base
from app.db.session import get_engine

if context.is_offline_mode():
    context.configure(url=get_settings().database_url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with get_engine().connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            # Servers that start together take turns. The number only has to be the same for all of them.
            connection.execute(text("SELECT pg_advisory_xact_lock(7283401)"))
            context.run_migrations()
