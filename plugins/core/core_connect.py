from __future__ import annotations

from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import CloudBot
    from cloudbot.clients.irc import IrcClient


@hook.on_connect(priority=0, clients="irc")
def conn_pass(conn: IrcClient) -> None:
    conn.set_pass(conn.config["connection"].get("password"))  # pyrefly: ignore[unknown-argument-type, partially-unknown-type, unknown-attribute-access] # TODO: type configs


@hook.on_connect(priority=10, clients=["irc"])
def conn_nick(conn: IrcClient) -> None:
    conn.nick = conn.target_nick
    conn.set_nick(conn.nick)


@hook.on_connect(priority=20, clients="irc")
def conn_user(conn: IrcClient, bot: CloudBot) -> None:
    conn.cmd(
        "USER",
        conn.config.get("user", "cloudbot"),  # pyrefly: ignore[unknown-argument-type, partially-unknown-type] # TODO: type configs
        "3",
        "*",
        conn.config.get("realname", "CloudBot - {repo_link}").format(  # pyrefly: ignore[unknown-argument-type, partially-unknown-type, unknown-attribute-access] # TODO: type configs
            repo_link=bot.repo_link
        ),
    )
