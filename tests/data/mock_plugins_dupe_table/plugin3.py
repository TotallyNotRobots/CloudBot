import sqlalchemy as sa

from cloudbot.util import database


def foo() -> None:
    return None


table = sa.Table("foo", database.metadata, sa.Column("bar", sa.String))
