"""PostgreSQL connectivity probe for the development environment."""

from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool

from server.config import Settings


class DatabaseConfigError(ValueError):
    """Configuration problem safe to display without exposing credentials."""


def connect_database(settings: Settings) -> Connection:
    database = settings.database
    required = {
        "database.host": database.host,
        "database.name": database.name,
        "database.user": database.user,
        "database.password": database.password.get_secret_value(),
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        raise DatabaseConfigError("Missing configuration: " + ", ".join(missing))

    url = URL.create(
        "postgresql+psycopg",
        username=database.user,
        password=database.password.get_secret_value(),
        host=database.host,
        port=database.port,
        database=database.name,
    )
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 3})
    return engine.connect()


def check_connection(settings: Settings) -> None:
    with connect_database(settings) as connection:
        connection.execute(text("SELECT 1")).scalar_one()


def check_test_record(settings: Settings) -> str:
    with connect_database(settings) as connection:
        name = connection.execute(text("SELECT name FROM test_table WHERE id = 1")).scalar_one_or_none()
    return name
