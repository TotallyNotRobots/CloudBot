from __future__ import annotations

from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.clients.irc import IrcClient


@hook.on_connect(priority=0, clients="irc")
def conn_pass(conn: IrcClient) -> None:
    conn.set_pass(conn.config.connection.password)


@hook.on_connect(priority=10, clients=["irc"])
def conn_nick(conn: IrcClient) -> None:
    conn.nick = conn.target_nick
    conn.set_nick(conn.nick)


@hook.on_connect(priority=20, clients="irc")
def conn_user(conn: IrcClient, bot: AbstractBot) -> None:
    conn.cmd(
        "USER",
        conn.config.user,
        "3",
        "*",
        conn.config.realname.format(repo_link=bot.repo_link),
    )
