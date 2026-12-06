from __future__ import annotations

import asyncio
import logging
import socket
from copy import copy
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.clients.irc import IrcClient
    from cloudbot.event_functions import EventMessage

socket.setdefaulttimeout(10)
logger = logging.getLogger("cloudbot")


# Auto-join on Invite (Configurable, defaults to True)
@hook.irc_raw("INVITE")
def invite(irc_paramlist, conn: Client) -> None:
    invite_join = conn.config.get("invite_join", True)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    chan = irc_paramlist[-1]

    if invite_join:
        conn.join(chan)


@hook.irc_raw("JOIN")
def on_join(chan, conn: IrcClient, nick) -> None:
    if conn.nick.casefold() == nick.casefold():
        conn.cmd("MODE", chan)


@hook.irc_raw("324")
def check_mode(irc_paramlist, conn: Client, message: EventMessage) -> None:
    # message(", ".join(irc_paramlist), "bloodygonzo")
    mode = irc_paramlist[2]
    require_reg = conn.config.get("require_registered_channels", False)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    if "r" not in mode and require_reg:
        message("I do not stay in unregistered channels", irc_paramlist[1])
        conn.part(irc_paramlist[1])


@hook.irc_raw("MODE")
def on_mode_change(conn: Client, irc_paramlist, message: EventMessage) -> None:
    require_reg = conn.config.get("require_registered_channels", False)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    chan = irc_paramlist[0]
    modes = irc_paramlist[1]
    new_modes = {}
    adding = True
    for c in modes:
        if c == "+":
            adding = True
        elif c == "-":
            adding = False
        else:
            new_modes[c] = adding

    if chan[0] == "#" and require_reg and not new_modes.get("r", True):
        message("I do not stay in unregistered channels", chan)
        conn.part(chan)


# Identify to NickServ (or other service)
@hook.irc_raw("004")
async def onjoin(conn: IrcClient, bot: AbstractBot) -> None:
    logger.info(
        "[%s|misc] Bot is sending join commands for network.", conn.name
    )
    nickserv = conn.config.get("nickserv")
    if nickserv and nickserv.get("enabled", True):  # pyrefly: ignore[unknown-attribute-access] # TODO: type configs
        logger.info("[%s|misc] Bot is authenticating with NickServ.", conn.name)
        nickserv_password = nickserv.get("nickserv_password", "")  # pyrefly: ignore[unknown-variable-type, unknown-attribute-access] # TODO: type configs
        nickserv_name = nickserv.get("nickserv_name", "nickserv")  # pyrefly: ignore[unknown-variable-type, unknown-attribute-access] # TODO: type configs
        nickserv_account_name = nickserv.get("nickserv_user", "")  # pyrefly: ignore[unknown-variable-type, unknown-attribute-access] # TODO: type configs
        nickserv_command = nickserv.get("nickserv_command", "IDENTIFY")  # pyrefly: ignore[unknown-variable-type, unknown-attribute-access] # TODO: type configs
        if nickserv_password:
            if (
                "censored_strings" in bot.config
                and nickserv_password in bot.config["censored_strings"]
            ):
                bot.config["censored_strings"].remove(nickserv_password)
            if nickserv_account_name:
                conn.message(
                    nickserv_name,  # pyrefly: ignore[unknown-argument-type] # TODO: type configs
                    f"{nickserv_command} {nickserv_account_name} {nickserv_password}",
                )
            else:
                conn.message(
                    nickserv_name,  # pyrefly: ignore[unknown-argument-type] # TODO: type configs
                    f"{nickserv_command} {nickserv_password}",
                )
            if "censored_strings" in bot.config:
                bot.config["censored_strings"].append(nickserv_password)
            await asyncio.sleep(1)

    # Should we oper up?
    oper_pw = conn.config.get("oper_pw", False)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    oper_user = conn.config.get("oper_user", False)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    if oper_pw and oper_user:
        out = f"OPER {oper_user} {oper_pw}"
        conn.send(out)
        # Make sure we finish oper-ing before continuing
        await asyncio.sleep(1)

    # Set bot modes
    mode = conn.config.get("mode")
    if mode:
        logger.info(
            "[%s|misc] Bot is setting mode on itself: %s",
            conn.name,
            mode,  # pyrefly: ignore[unknown-argument-type] # TODO: type configs
        )
        conn.cmd("MODE", conn.nick, mode)  # pyrefly: ignore[unknown-argument-type] # TODO: type configs

    log_chan = conn.config.get("log_channel")
    if log_chan:
        if " " in log_chan:
            log_chan, key = log_chan.split(None, 1)  # pyrefly: ignore[unknown-variable-type, unknown-attribute-access] # TODO: type configs
        else:
            key = None

        conn.join(log_chan, key)  # pyrefly: ignore[unknown-argument-type, partially-unknown-type] # TODO: type configs

    conn.ready = True
    logger.info(
        "[%s|misc] Bot has finished sending join commands for network.",
        conn.name,
    )


@hook.irc_raw("376")
async def do_joins(conn: IrcClient) -> None:
    """
    Join config defined channels

    :param cloudbot.client.Client conn: Connecting client
    """
    while not conn.ready:
        await asyncio.sleep(1)

    chans = copy(conn.config_channels)

    # Join config-defined channels
    join_throttle = conn.config.get("join_throttle", 0.4)  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    logger.info("[%s|misc] Bot is joining channels for network.", conn.name)
    for channel in chans:
        if isinstance(channel, dict):
            chan = channel["name"]
            key = channel.get("key")
        elif isinstance(channel, list):
            chan = channel[0]
            if len(channel) > 1:
                key = channel[1]
            else:
                key = None
        elif " " in channel:
            chan, key = channel.split(None, 1)
        else:
            chan = channel
            key = None

        conn.join(chan, key)
        await asyncio.sleep(join_throttle)  # pyrefly: ignore[unknown-argument-type, partially-unknown-type] # TODO: type configs


@hook.irc_raw("433")
def on_nick_in_use(conn: IrcClient, irc_paramlist) -> None:
    conn.nick = f"{irc_paramlist[1]}_"
    conn.cmd("NICK", conn.nick)


@hook.irc_raw("432", singlethread=True)
async def on_invalid_nick(conn: IrcClient) -> None:
    nick = conn.config["nick"]  # pyrefly: ignore[unknown-variable-type, partially-unknown-type] # TODO: type configs
    conn.nick = nick
    conn.cmd("NICK", conn.nick)  # pyrefly: ignore[unknown-argument-type, unknown-attribute-access] # TODO: type configs
    # Just in case, we make sure to wait at least 30 seconds between sending this
    await asyncio.sleep(30)
