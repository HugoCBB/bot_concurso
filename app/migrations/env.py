import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from alembic import context
from dotenv import load_dotenv

sys.path.insert(0, os.path.abspath(os.path.dirname(os.path.dirname(__file__))))

load_dotenv()

from infra.db import Base, DATABASE_URL

def _exigir_url_explicita() -> None:
    """Falha cedo quando DATABASE_URL nao foi definida no ambiente.

    Secret nao configurado no GitHub Actions chega como "", e a configuracao
    cai no default local -- que nunca existe num runner de CI. A checagem e
    pela presenca da variavel, nao por casar "localhost" no texto, que barrava
    tambem o uso legitimo em desenvolvimento.
    """
    if os.getenv("DATABASE_URL", "").strip():
        return

    raise SystemExit(
        "DATABASE_URL nao esta definida. Em CI, configure o secret DATABASE_URL "
        "com a URL do Session pooler do Supabase: "
        "postgresql+psycopg://postgres.<ref>:<senha>@aws-...pooler.supabase.com:5432/postgres?sslmode=require"
    )


if os.getenv("ALEMBIC_REQUIRE_EXPLICIT_URL", "").lower() in ("1", "true", "yes"):
    _exigir_url_explicita()

from sqlalchemy.engine import make_url

_safe_url = make_url(DATABASE_URL).render_as_string(hide_password=True)
print(f"[alembic] conectando em: {_safe_url}")

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
