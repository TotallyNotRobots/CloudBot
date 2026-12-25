from __future__ import annotations

import datetime as dt
import random
import time
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest

from cloudbot.event import CommandEvent, Event
from cloudbot.hook import CommandFuncHook
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook
from plugins import duckhunt
from plugins.duckhunt import ChannelState
from tests.util import with_frozen_time, wrap_hook_response
from tests.util.mock_conn import MockClient
from tests.util.mock_db import MockDB, with_mock_db
from tests.util.mock_irc_client import MockIrcClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot, MockBotFactory


@pytest.mark.parametrize(
    ("prefix", "items", "result"),
    [
        (
            "Duck friend scores in #TestChannel: ",
            {"testuser": 5, "testuser1": 1},
            "Duck friend scores in #TestChannel: "
            "\x02t\u200bestuser\x02: 5 \u2022 \x02t\u200bestuser1\x02: 1",
        )
    ],
)
@with_mock_db()
def test_top_list(prefix, items, result) -> None:
    assert duckhunt.top_list(prefix, items.items()) == result


@pytest.mark.asyncio
async def test_update_score(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    mock_db.add_row(
        duckhunt.DuckHunt,
        network="net",
        chan="#chan",
        name="nick",
        shot=1,
        befriend=3,
    )
    session = mock_db.session()

    conn = MockClient(bot=bot, name="net")
    chan = "#chan"
    res = duckhunt.update_score("nick", chan, session, conn, shoot=1)
    assert res == {"shoot": 2, "friend": 3}
    assert mock_db.get_data(duckhunt.DuckHunt) == [
        ("net", "nick", 2, 3, "#chan")
    ]


@pytest.mark.asyncio
async def test_display_scores(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)

    session = mock_db.session()

    conn = MockClient(bot=bot)

    chan = "#TestChannel"
    chan1 = "#TestChannel1"

    duckhunt.update_score("TestUser", chan, session, conn, 5, 4)
    duckhunt.update_score("TestUser1", chan, session, conn, 1, 7)
    duckhunt.update_score("OtherUser", chan1, session, conn, 9, 2)

    expected_testchan_friend_scores = {"testuser": 4, "testuser1": 7}

    actual_testchan_friend_scores = duckhunt.get_channel_scores(
        session, duckhunt.SCORE_TYPES["friend"], conn, chan
    )

    assert actual_testchan_friend_scores == expected_testchan_friend_scores

    chan_friends = (
        "Duck friend scores in #TestChannel: "
        "\x02t\u200bestuser1\x02: 7 \u2022 \x02t\u200bestuser\x02: 4"
    )

    chan_kills = (
        "Duck killer scores in #TestChannel: "
        "\x02t\u200bestuser\x02: 5 \u2022 \x02t\u200bestuser1\x02: 1"
    )

    global_friends = (
        "Duck friend scores across the network: "
        "\x02t\u200bestuser1\x02: 7"
        " \u2022 \x02t\u200bestuser\x02: 4"
        " \u2022 \x02o\u200btheruser\x02: 2"
    )

    global_kills = (
        "Duck killer scores across the network: "
        "\x02o\u200btheruser\x02: 9"
        " \u2022 \x02t\u200bestuser\x02: 5"
        " \u2022 \x02t\u200bestuser1\x02: 1"
    )

    average_friends = (
        "Duck friend scores across the network: "
        "\x02t\u200bestuser1\x02: 7"
        " \u2022 \x02t\u200bestuser\x02: 4"
        " \u2022 \x02o\u200btheruser\x02: 2"
    )

    average_kills = (
        "Duck killer scores across the network: "
        "\x02o\u200btheruser\x02: 9"
        " \u2022 \x02t\u200bestuser\x02: 5"
        " \u2022 \x02t\u200bestuser1\x02: 1"
    )

    event = MagicMock()

    assert duckhunt.friends("", event, chan, conn, session) == chan_friends

    assert duckhunt.killers("", event, chan, conn, session) == chan_kills

    assert (
        duckhunt.friends("global", event, chan, conn, session) == global_friends
    )

    assert (
        duckhunt.killers("global", event, chan, conn, session) == global_kills
    )

    assert (
        duckhunt.friends("average", event, chan, conn, session)
        == average_friends
    )

    assert (
        duckhunt.killers("average", event, chan, conn, session) == average_kills
    )

    event.reset_mock()

    assert duckhunt.killers("#channel", event, chan, conn, session) is None

    assert event.notice_doc.call_count == 1


@with_mock_db()
def test_ignore_integration() -> None:
    event = MagicMock()
    event.chan = "#chan"
    event.mask = "nick!user@host"
    event.host = "host"

    ignore_plugin = MagicMock()

    ignore_plugin.code.is_ignored.return_value = True

    plugins = {"core.ignore": ignore_plugin}

    def find_plugin(name):
        return plugins.get(name)

    event.bot.plugin_manager.find_plugin = find_plugin

    conn = event.conn
    conn.name = "testconn"

    tbl = duckhunt.get_state_table(conn.name, event.chan)
    tbl.game_on = True
    tbl.duck_status = 0

    duckhunt.increment_msg_counter(event, conn, "#chan")

    assert not tbl.masks

    ignore_plugin.code.is_ignored.return_value = False

    duckhunt.increment_msg_counter(event, conn, "#chan")

    assert tbl.masks == [event.host]


@pytest.mark.asyncio
async def test_no_duck_kick_opt_out(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckStatus)
    with patch.object(duckhunt, "is_opt_out") as mocked:
        mocked.return_value = True
        db = mock_db.session()
        conn = MockClient(bot=bot)
        event = MagicMock()
        chan = "#foo"
        res = duckhunt.no_duck_kick(db, "foo", chan, conn, event.notice_doc)
        assert res is None
        assert mock_db.get_data(duckhunt.DuckStatus) == []
        assert event.mock_calls == []


@pytest.mark.asyncio
async def test_stop_hunt_opt_out(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckStatus)
    with patch.object(duckhunt, "is_opt_out") as mocked:
        mocked.return_value = True
        db = mock_db.session()
        conn = MockClient(bot=bot)
        chan = "#foo"
        res = duckhunt.stop_hunt(db, chan, conn)
        assert res is None
        assert mock_db.get_data(duckhunt.DuckStatus) == []


@pytest.mark.asyncio
async def test_start_hunt_opt_out(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckStatus)
    with patch.object(duckhunt, "is_opt_out") as mocked:
        mocked.return_value = True
        db = mock_db.session()
        conn = MockClient(bot=bot)
        event = MagicMock()
        chan = "#foo"
        res = duckhunt.start_hunt(db, chan, event.message, conn)
        assert res is None
        assert event.mock_calls == []
        assert mock_db.get_data(duckhunt.DuckStatus) == []


@pytest.mark.asyncio
async def test_start_hunt(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckStatus)
    db = mock_db.session()
    conn = MockClient(bot=bot)
    event = MagicMock()
    chan = "#foo"
    res = duckhunt.start_hunt(db, chan, event.message, conn)
    assert res is None
    assert event.mock_calls == [
        call.message(
            "Ducks have been spotted nearby. See how many you can shoot or save. use .bang to shoot or .befriend to save them. NOTE: Ducks now appear as a function of time and channel activity.",
            "#foo",
        )
    ]
    assert mock_db.get_data(duckhunt.DuckStatus) == [
        ("testconn", "#foo", True, False)
    ]


@pytest.mark.asyncio
async def test_duck_migrate_no_data(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    conn = MockClient(bot=bot)
    event = MagicMock()
    db = mock_db.session()
    text = "a b"
    message = event.message
    res = duckhunt.duck_merge(text, conn, db, message)
    assert res == "There are no duck scores to migrate from a"
    assert event.mock_calls == []
    assert mock_db.get_data(duckhunt.DuckHunt) == []


@pytest.mark.asyncio
async def test_duck_migrate(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    conn = MockClient(bot=bot)
    conn.name = "foo"
    mock_db.add_row(
        duckhunt.DuckHunt,
        network=conn.name,
        name="bar",
        shot=12,
        befriend=10,
        chan="#test",
    )

    mock_db.add_row(
        duckhunt.DuckHunt,
        network=conn.name,
        name="bar",
        shot=9,
        befriend=8,
        chan="#test1",
    )

    mock_db.add_row(
        duckhunt.DuckHunt,
        network=conn.name,
        name="other",
        shot=3,
        befriend=0,
        chan="#test1",
    )

    event = MagicMock()
    db = mock_db.session()
    text = "bar other"
    message = event.message
    res = duckhunt.duck_merge(text, conn, db, message)

    assert event.mock_calls == [
        call.message(
            "Migrated 21 duck kills and 18 duck friends from bar to other"
        )
    ]
    assert mock_db.get_data(duckhunt.DuckHunt) == [
        ("foo", "other", 12, 8, "#test1"),
        ("foo", "other", 12, 10, "#test"),
    ]
    assert res is None


@pytest.mark.asyncio
async def test_duck_stats_user_single_chan(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    chan = "#foo"
    nick = "foobar"
    conn = MockClient(bot=bot)
    mock_db.add_row(
        duckhunt.DuckHunt,
        network=conn.name,
        name=nick,
        shot=20,
        befriend=18,
        chan=chan.lower(),
    )
    event = MagicMock()
    db = mock_db.session()
    text = ""
    message = event.message
    res = duckhunt.ducks_user(text, nick, chan, conn, db, message)
    assert res is None
    assert event.mock_calls == [
        call.message(
            "foobar has killed 20 ducks and befriended 18 ducks in #foo."
        )
    ]


@pytest.mark.asyncio
async def test_duck_stats_no_data(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    conn = MockClient(bot=bot)
    event = MagicMock()
    chan = "#foo"
    db = mock_db.session()
    res = duckhunt.duck_stats(chan, conn, db, event.message)
    assert (
        res
        == "It looks like there has been no duck activity on this channel or network."
    )
    assert event.mock_calls == []


@pytest.mark.asyncio
async def test_duck_stats(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(duckhunt.DuckHunt)
    conn = MockClient(bot=bot)
    cmd_hook = CommandFuncHook(duckhunt.duck_stats)
    cmd_hook.add_hook(["duckstats"], {})
    hook = CommandHook(Plugin("", "", "", MockModule()), cmd_hook)
    chan = "#chan"
    event = CommandEvent(
        bot=bot,
        conn=conn,
        hook=hook,
        base_event=Event(bot=bot, conn=conn, hook=hook, channel=chan),
        text="",
        triggered_command="duckstats",
        cmd_prefix=".",
    )
    mock_db.load_data(
        duckhunt.DuckHunt,
        [
            {
                "network": conn.name,
                "name": "user",
                "shot": 4,
                "befriend": 6,
                "chan": chan,
            },
            {
                "network": f"{conn.name}1",
                "name": "otheruser",
                "shot": 8,
                "befriend": 10,
                "chan": f"{chan}2",
            },
            {
                "network": conn.name,
                "name": "user2",
                "shot": 40,
                "befriend": 16,
                "chan": f"{chan}3",
            },
            {
                "network": conn.name,
                "name": "user5",
                "shot": 4,
                "befriend": 6,
                "chan": chan,
            },
        ],
    )

    event.prepare_threaded()
    res = wrap_hook_response(duckhunt.duck_stats, event)
    event.close_threaded()
    assert res == [
        (
            "message",
            (
                "#chan",
                "\x02Duck Stats:\x02 8 killed and 12 befriended in \x02#chan\x02. Across 2 channels \x0248\x02 ducks have been killed and \x0228\x02 befriended. \x02Top Channels:\x02 \x02#chan3\x02 with 40 kills and \x02#chan3\x02 with 16 friends",
            ),
        )
    ]
    assert conn.mock_calls == []


class TestOptOut:
    def test_opt_out(self, mock_db: MockDB) -> None:
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.add_row(duckhunt.HuntOptOut, network="net", chan="#chan")
        duckhunt.load_optout(mock_db.session())
        assert duckhunt.is_opt_out("net", "#chan")
        assert not duckhunt.is_opt_out("net2", "#chan")

    @pytest.mark.asyncio
    async def test_set_opt_out_on(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        conn = MockClient(bot=bot, name="net")
        res = duckhunt.hunt_opt_out(
            "add #chan", "#chan", mock_db.session(), conn
        )
        assert res == "The duckhunt has been successfully disabled in #chan."
        assert mock_db.get_data(duckhunt.HuntOptOut) == [("net", "#chan")]

    @pytest.mark.asyncio
    async def test_set_opt_out_off(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)
        mock_db.add_row(duckhunt.HuntOptOut, chan="#chan", network="net")

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        conn = MockClient(bot=bot, name="net")
        assert duckhunt.is_opt_out("net", "#chan")
        res = duckhunt.hunt_opt_out(
            "remove #chan", "#chan", mock_db.session(), conn
        )
        assert res is None
        assert mock_db.get_data(duckhunt.HuntOptOut) == []


class TestStatus:
    def test_load(self, mock_db: MockDB) -> None:
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        mock_db.add_row(
            duckhunt.DuckStatus,
            network="net",
            chan="#chan",
            active=True,
            duck_kick=True,
        )
        duckhunt.load_status(mock_db.session())
        state = duckhunt.get_state_table("net", "#chan")
        assert state.game_on
        assert state.no_duck_kick

    @pytest.mark.asyncio
    async def test_save_and_load(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        duckhunt.load_status(mock_db.session())
        conn = MockClient(bot=bot, name="net")
        duckhunt.set_game_state(mock_db.session(), conn, "#foo", active=True)
        state = duckhunt.get_state_table("net", "#foo")
        assert state.game_on
        assert not state.no_duck_kick

    def test_save_all(self, mock_db: MockDB) -> None:
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        duckhunt.load_status(mock_db.session())
        duckhunt.game_status["net"]["#chan"] = state = duckhunt.ChannelState()
        state.next_duck_time = 7
        state.no_duck_kick = True
        duckhunt.save_status(mock_db.session(), _sleep=False)
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", False, True)
        ]

    def test_save_on_exit(self, mock_db: MockDB) -> None:
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        duckhunt.load_status(mock_db.session())
        duckhunt.game_status["net"]["#chan"] = state = duckhunt.ChannelState()
        state.next_duck_time = 7
        state.no_duck_kick = True
        duckhunt.save_on_exit(mock_db.session())
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", False, True)
        ]


class TestStartHunt:
    @pytest.mark.asyncio
    async def test_start_hunt(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.HuntOptOut)
        duckhunt.load_optout(mock_db.session())
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        duckhunt.load_status(mock_db.session())
        conn = MockClient(bot=bot, name="net")
        message = MagicMock()
        res = duckhunt.start_hunt(mock_db.session(), "#chan", message, conn)
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", True, False)
        ]
        assert message.mock_calls == [
            call(
                "Ducks have been spotted nearby. See how many you can shoot or save. use .bang to shoot or .befriend to save them. NOTE: Ducks now appear as a function of time and channel activity.",
                "#chan",
            )
        ]
        assert res is None


class TestStopHunt:
    @pytest.mark.asyncio
    async def test_stop_hunt(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.HuntOptOut)
        duckhunt.load_optout(mock_db.session())
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        mock_db.add_row(
            duckhunt.DuckStatus,
            network="net",
            chan="#chan",
            active=True,
            duck_kick=False,
        )
        duckhunt.load_status(mock_db.session())
        conn = MockClient(bot=bot, name="net")
        res = duckhunt.stop_hunt(mock_db.session(), "#chan", conn)
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", False, False)
        ]
        assert res == "the game has been stopped."


class TestDuckKick:
    @pytest.mark.asyncio
    async def test_enable_duck_kick(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.HuntOptOut)
        duckhunt.load_optout(mock_db.session())
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        mock_db.add_row(
            duckhunt.DuckStatus,
            network="net",
            chan="#chan",
            active=True,
            duck_kick=False,
        )
        duckhunt.load_status(mock_db.session())
        conn = MockClient(bot=bot, name="net")
        notice_doc = MagicMock()
        res = duckhunt.no_duck_kick(
            mock_db.session(), "enable", "#chan", conn, notice_doc
        )
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", True, True)
        ]
        assert (
            res
            == "users will now be kicked for shooting or befriending non-existent ducks. The bot needs to have appropriate flags to be able to kick users for this to work."
        )
        assert notice_doc.mock_calls == []

    @pytest.mark.asyncio
    async def test_disable_duck_kick(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.HuntOptOut)
        duckhunt.load_optout(mock_db.session())
        duckhunt.game_status.clear()
        mock_db.create_table(duckhunt.DuckStatus)
        mock_db.add_row(
            duckhunt.DuckStatus,
            network="net",
            chan="#chan",
            active=True,
            duck_kick=True,
        )
        duckhunt.load_status(mock_db.session())
        conn = MockClient(bot=bot, name="net")
        notice_doc = MagicMock()
        res = duckhunt.no_duck_kick(
            mock_db.session(), "disable", "#chan", conn, notice_doc
        )
        assert mock_db.get_data(duckhunt.DuckStatus) == [
            ("net", "#chan", True, False)
        ]
        assert res == "kicking for non-existent ducks has been disabled."
        assert notice_doc.mock_calls == []


class TestAttack:
    @pytest.mark.asyncio
    @with_frozen_time()
    async def test_shoot(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)

        mock_db.add_row(
            duckhunt.DuckStatus, network="net", chan="#chan", active=True
        )

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        state = duckhunt.get_state_table("net", "#chan")
        state.duck_status = 1
        state.duck_time = dt.datetime.now().timestamp() - 3600.0

        conn = MockIrcClient(bot=bot, name="net", nick="bot")
        event = MagicMock()
        with patch.object(duckhunt, "hit_or_miss") as p:
            p.return_value = 0
            res = duckhunt.bang("nick", "#chan", mock_db.session(), conn, event)

        assert res is None
        assert event.mock_calls == [
            call.message(
                "nick you shot a duck in 3600.000 seconds! You have killed 1 duck in #chan."
            )
        ]
        assert mock_db.get_data(duckhunt.DuckHunt) == [
            ("net", "nick", 1, 0, "#chan")
        ]

    @pytest.mark.asyncio
    @with_frozen_time()
    async def test_befriend(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)

        mock_db.add_row(
            duckhunt.DuckStatus, network="net", chan="#chan", active=True
        )

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        state = duckhunt.get_state_table("net", "#chan")
        state.duck_status = 1
        state.duck_time = dt.datetime.now().timestamp() - 3600.0

        conn = MockIrcClient(bot=bot, name="net", nick="bot")
        event = MagicMock()
        with patch.object(duckhunt, "hit_or_miss") as p:
            p.return_value = 1
            res = duckhunt.befriend(
                "nick", "#chan", mock_db.session(), conn, event
            )

        assert res is None
        assert event.mock_calls == [
            call.message(
                "nick you befriended a duck in 3600.000 seconds! You have made friends with 1 duck in #chan."
            )
        ]
        assert mock_db.get_data(duckhunt.DuckHunt) == [
            ("net", "nick", 0, 1, "#chan")
        ]

    @pytest.mark.asyncio
    @with_frozen_time()
    async def test_miss(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        random.seed(0)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)

        mock_db.add_row(
            duckhunt.DuckStatus, network="net", chan="#chan", active=True
        )

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        state = duckhunt.get_state_table("net", "#chan")
        state.duck_status = 1
        state.duck_time = dt.datetime.now().timestamp() - 3600.0

        conn = MockIrcClient(bot=bot, name="net", nick="bot")
        event = MagicMock()
        with patch.object(duckhunt, "hit_or_miss") as p:
            p.return_value = 0.06
            res = duckhunt.befriend(
                "nick", "#chan", mock_db.session(), conn, event
            )

        assert (
            res
            == "Who knew ducks could be so picky? You can try again in 7 seconds."
        )
        assert event.mock_calls == []
        assert mock_db.get_data(duckhunt.DuckHunt) == []
        duckhunt.scripters.clear()

    @pytest.mark.asyncio
    @with_frozen_time()
    async def test_miss_scripter(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        random.seed(0)
        mock_db.create_table(duckhunt.DuckHunt)
        mock_db.create_table(duckhunt.HuntOptOut)
        mock_db.create_table(duckhunt.DuckStatus)

        mock_db.add_row(
            duckhunt.DuckStatus, network="net", chan="#chan", active=True
        )

        duckhunt.load_optout(mock_db.session())
        duckhunt.load_status(mock_db.session())

        state = duckhunt.get_state_table("net", "#chan")
        state.duck_status = 1
        state.duck_time = dt.datetime.now().timestamp() - 0.5

        conn = MockIrcClient(bot=bot, name="net", nick="bot")
        event = MagicMock()
        res = duckhunt.befriend("nick", "#chan", mock_db.session(), conn, event)

        assert (
            res
            == "Who knew ducks could be so picky? You tried friending that duck in 0.500 seconds, that's mighty fast. Are you sure you aren't a script? Take a 2 hour cool down."
        )
        assert event.mock_calls == []
        assert mock_db.get_data(duckhunt.DuckHunt) == []
        assert duckhunt.scripters == {"nick": time.time() + 7200}
        duckhunt.scripters.clear()


@pytest.mark.parametrize(
    ("seed", "expected_tail", "expected_body", "expected_noise"),
    [
        (
            0,
            "\u30fb\u309c\u309c\u30fb\u3002\u3002\u30fb \u200b \u309c\u309c",
            "\\\u200b_\xf6< ",
            "FLAP FLAP\u200b!",
        ),
        (
            5,
            "\u30fb\u309c\u309c\u30fb\u3002 \u200b \u3002\u30fb\u309c\u309c",
            "\\_\xf3\u200b< ",
            "quack\u200b!",
        ),
    ],
)
def test_generate_duck(
    seed: int, expected_tail: str, expected_body: str, expected_noise: str
) -> None:
    """
    Test the generate_duck function.
    """
    random.seed(seed)
    assert duckhunt.generate_duck() == (
        expected_tail,
        expected_body,
        expected_noise,
    )


def test_should_deploy_no_messages_default_config(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    assert not cs.should_deploy(conn)


def test_should_deploy_not_enough_messages_default_config(
    mock_bot: MockBot,
) -> None:
    conn = MockClient(bot=mock_bot)
    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c", "d", "e"])
    cs.messages += 4
    assert not cs.should_deploy(conn)


def test_should_deploy_default_config(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c", "d", "e", "g", "f"])
    cs.messages += 12
    assert cs.should_deploy(conn)


def test_should_deploy_bot_config(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    conn.bot.settings.plugins.duckhunt.minimum_messages = 2
    conn.bot.settings.plugins.duckhunt.minimum_users = 4
    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c", "d"])
    cs.messages += 2
    assert cs.should_deploy(conn)


def test_should_deploy_not_enough_messages_bot_config(
    mock_bot: MockBot,
) -> None:
    conn = MockClient(bot=mock_bot)
    conn.bot.settings.plugins.duckhunt.minimum_messages = 2
    conn.bot.settings.plugins.duckhunt.minimum_users = 4

    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c"])
    cs.messages += 2
    assert not cs.should_deploy(conn)


def test_should_deploy_conn_config(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    conn.bot.settings.plugins.duckhunt.minimum_messages = 2
    conn.bot.settings.plugins.duckhunt.minimum_users = 4
    conn.config.plugins.duckhunt.minimum_messages = 4
    conn.config.plugins.duckhunt.minimum_users = 7

    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c", "d"])
    cs.messages += 2
    assert not cs.should_deploy(conn)


def test_should_deploy_not_enough_messages_conn_config(
    mock_bot: MockBot,
) -> None:
    conn = MockClient(bot=mock_bot)
    conn.bot.settings.plugins.duckhunt.minimum_messages = 2
    conn.bot.settings.plugins.duckhunt.minimum_users = 4
    conn.config.plugins.duckhunt.minimum_messages = 1
    conn.config.plugins.duckhunt.minimum_users = 1

    cs = ChannelState()
    cs.game_on = True
    cs.duck_status = 0
    cs.next_duck_time = 0

    cs.masks.extend(["a", "b", "c"])
    cs.messages += 2
    assert cs.should_deploy(conn)
