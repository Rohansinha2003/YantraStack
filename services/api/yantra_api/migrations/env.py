"""Alembic environment. The engine comes from the application, or from YANTRA_DATABASE_URL."""

from typing import Any

from alembic import context
from yantra_api.db import Database, default_url
from yantra_api.models import Base, Utc
from yantrastack.client import home_dir

engine = context.config.attributes.get("engine") or Database(default_url(home_dir())).engine



def render(kind: str, item: object, _: object) -> str | bool:
    """Migrations must keep working after the models change, so they do not refer to them."""
    return "sa.DateTime(timezone=True)" if kind == "type" and isinstance(item, Utc) else False


options: dict[str, Any] = {"target_metadata": Base.metadata, "render_item": render}
if context.is_offline_mode():
    context.configure(url=str(engine.url), literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, **options, render_as_batch=engine.dialect.name == "sqlite", compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
