from __future__ import annotations

from typing import TYPE_CHECKING

from cloudbot import hook
from plugins.core import server_info

if TYPE_CHECKING:
    from cloudbot.client import Client
    from cloudbot.clients.irc import IrcClient
    from cloudbot.event import Event

# Messages
NO_MODE = "Mode character {char!r} does not seem to exist on this network."
MODE_CMD_LOG = "{nick} used {cmd} to set {mode} on {target} in {channel}."
MODE_CMD_NO_TARGET_LOG = "{nick} used {cmd} to set {mode} in {channel}."
TOPIC_CHANGE = "{nick} used TOPIC to set the topic in {channel} to {text}."
KICK_LOG = "{nick} used KICK to kick {target} in {channel}."
REMOVE_LOG = "{nick} used REMOVE on {target} in {channel} because {reason!r}."


def check_for_chan_mode(
    char: str, mode_warn: bool, event: Event, conn: Client
) -> bool:
    serv_info = server_info.get_server_info(conn)
    modes = serv_info.channel_modes
    status = serv_info.statuses
    if char in modes or char in status:
        return True

    if mode_warn:
        event.notice(NO_MODE.format(char=char))

    return False


def mode_cmd(
    mode: str,
    action: str,
    param: str,
    event: Event,
    conn: IrcClient,
    mode_warn: bool = True,
) -> bool:
    """generic mode setting function"""
    chan = event.chan
    nick = event.nick
    if not check_for_chan_mode(mode[1], mode_warn, event, conn):
        return False

    split = param.split(" ")
    if split[0].startswith("#"):
        channel = split[0]
        target = split[1]
    else:
        channel = chan
        target = split[0]

    event.notice(f"Attempting to {action} {target} in {channel}...")
    event.admin_log(
        MODE_CMD_LOG.format(
            nick=nick, cmd=action, mode=mode, target=target, channel=channel
        )
    )
    conn.send(f"MODE {channel} {mode} {target}")

    return True


def mode_cmd_no_target(
    mode: str,
    action: str,
    param: str,
    event: Event,
    conn: IrcClient,
    mode_warn: bool = True,
) -> bool:
    """generic mode setting function without a target"""
    chan = event.chan
    if not check_for_chan_mode(mode[1], mode_warn, event, conn):
        return False

    split = param.split(" ")
    if split[0].startswith("#"):
        channel = split[0]
    else:
        channel = chan

    event.notice(f"Attempting to {action} {channel}...")
    event.admin_log(
        MODE_CMD_NO_TARGET_LOG.format(
            nick=event.nick, cmd=action, mode=mode, channel=channel
        )
    )
    conn.send(f"MODE {channel} {mode}")
    return True


def do_extban(
    char: str,
    action: str,
    param: str,
    event: Event,
    conn: IrcClient,
    adding: bool = True,
) -> bool:
    serv_info = server_info.get_server_info(conn)
    if serv_info.extbans is None or char not in serv_info.extbans:
        return False

    extban_pfx = serv_info.extban_prefix

    split = param.split(" ")
    if split[0].startswith("#"):
        channel = split[0]
        target = split[1]
        param = f"{channel} {extban_pfx}{char}:{target}"
    else:
        target = split[0]
        param = f"{extban_pfx}{char}:{target}"

    mode_cmd("+b" if adding else "-b", action, param, event, conn)
    return True


@hook.command(permissions=["op_ban", "op", "chanop"], clients=["irc"])
def ban(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - bans <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("+b", "ban", text, event, conn)


@hook.command(permissions=["op_ban", "op", "chanop"], clients=["irc"])
def unban(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - unbans <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("-b", "unban", text, event, conn)


@hook.command(permissions=["op_quiet", "op", "chanop"], clients=["irc"])
def quiet(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - quiets <user> in [channel], or in the caller's channel if no channel is specified"""
    if mode_cmd("+q", "quiet", text, event, conn, False):
        return

    if not do_extban("m", "quiet", text, event, conn, True):
        event.notice("Unable to set +q or a mute extban on this network.")


@hook.command(permissions=["op_quiet", "op", "chanop"], clients=["irc"])
def unquiet(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - unquiets <user> in [channel], or in the caller's channel if no channel is specified"""
    if mode_cmd("-q", "unquiet", text, event, conn, False):
        return

    if not do_extban("m", "unquiet", text, event, conn, False):
        event.notice("Unable to unset +q or a mute extban on this network.")


@hook.command(permissions=["op_voice", "op", "chanop"], clients=["irc"])
def voice(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - voices <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("+v", "voice", text, event, conn)


@hook.command(permissions=["op_voice", "op", "chanop"], clients=["irc"])
def devoice(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - devoices <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("-v", "devoice", text, event, conn)


@hook.command(permissions=["op_op", "op", "chanop"], clients=["irc"])
def op(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - ops <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("+o", "op", text, event, conn)


@hook.command(permissions=["op_op", "op", "chanop"], clients=["irc"])
def deop(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] <user> - deops <user> in [channel], or in the caller's channel if no channel is specified"""
    mode_cmd("-o", "deop", text, event, conn)


@hook.command(permissions=["op_topic", "op", "chanop"], clients=["irc"])
def topic(
    text: str, conn: IrcClient, chan: str, nick: str, event: Event
) -> None:
    """[channel] <topic> - changes the topic to <topic> in [channel], or in the caller's channel
    if no channel is specified"""
    split = text.split(" ")
    if split[0].startswith("#"):
        msg = " ".join(split[1:])
        chan = split[0]
    else:
        msg = " ".join(split)

    event.admin_log(TOPIC_CHANGE.format(nick=nick, channel=chan, text=msg))
    conn.send(f"TOPIC {chan} :{msg}")


@hook.command(permissions=["op_kick", "op", "chanop"], clients=["irc"])
def kick(
    text: str, chan: str, conn: IrcClient, nick: str, event: Event
) -> None:
    """[channel] <user> - kicks <user> from [channel], or from the caller's channel if no channel is specified"""
    split = text.split(" ")

    if split[0].startswith("#"):
        channel = split[0]
        target = split[1]
        if len(split) > 2:
            reason = " ".join(split[2:])
            out = f"KICK {channel} {target} :{reason}"
        else:
            out = f"KICK {channel} {target}"
    else:
        channel = chan
        target = split[0]
        if len(split) > 1:
            reason = " ".join(split[1:])
            out = f"KICK {channel} {target} :{reason}"
        else:
            out = f"KICK {channel} {target}"

    event.notice(f"Attempting to kick {target} from {channel}...")
    event.admin_log(KICK_LOG.format(nick=nick, target=target, channel=channel))
    conn.send(out)


@hook.command(permissions=["op_rem", "op", "chanop"], clients=["irc"])
def remove(
    text: str, chan: str, conn: IrcClient, nick: str, event: Event
) -> None:
    """<user> - force removes <user> from the caller's channel."""
    split = text.split(" ")
    user = split[0]
    if len(split) > 1:
        reason = f"{' '.join(split[1:])} requested by {nick}"
    else:
        reason = f"requested by {nick}."

    out = f"REMOVE {user} {chan} :{reason}"
    event.admin_log(
        REMOVE_LOG.format(nick=nick, target=user, channel=chan, reason=reason)
    )
    conn.send(out)


@hook.command(
    permissions=["op_mute", "op", "chanop"], clients=["irc"], autohelp=False
)
def mute(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] - mutes [channel], or in the caller's channel if no channel is specified"""
    mode_cmd_no_target("+m", "mute", text, event, conn)


@hook.command(
    permissions=["op_mute", "op", "chanop"], clients=["irc"], autohelp=False
)
def unmute(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] - unmutes [channel], or in the caller's channel if no channel is specified"""
    mode_cmd_no_target("-m", "unmute", text, event, conn)


@hook.command(
    permissions=["op_lock", "op", "chanop"], clients=["irc"], autohelp=False
)
def lock(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] - locks [channel], or in the caller's channel if no channel is specified"""
    mode_cmd_no_target("+i", "lock", text, event, conn)


@hook.command(
    permissions=["op_lock", "op", "chanop"], clients=["irc"], autohelp=False
)
def unlock(text: str, event: Event, conn: IrcClient) -> None:
    """[channel] - unlocks [channel], or in the caller's channel if no channel is specified"""
    mode_cmd_no_target("-i", "unlock", text, event, conn)
