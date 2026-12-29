from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

from plugins import quote
from tests.util import with_frozen_time

if TYPE_CHECKING:
    from tests.util.mock_db import MockDB


@with_frozen_time()
def test_add_quote(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)
    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    assert quote.add_quote(db, chan, target, sender, msg) == "Quote added."
    assert mock_db.get_data(quote.Quote) == [
        (chan, target, sender, msg, dt.datetime.now(), False)
    ]


@with_frozen_time()
def test_add_quote_existing(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)

    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    mock_db.load_data(
        quote.Quote,
        [
            {
                "chan": chan,
                "nick": target,
                "add_nick": sender,
                "msg": msg,
                "time": dt.datetime.min,
            }
        ],
    )
    assert (
        quote.add_quote(db, chan, target, sender, msg)
        == "Message already stored, doing nothing."
    )
    assert mock_db.get_data(quote.Quote) == [
        ("#foo", "bar", "baz", "Some test quote", dt.datetime.min, False)
    ]


@with_frozen_time()
def test_quote_cmd_add(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)
    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    text = f"add {target} {msg}"
    event = MagicMock()
    res = quote.quote(text, sender, chan, db, event)
    assert res is None
    assert mock_db.get_data(quote.Quote) == [
        (chan, target, sender, msg, dt.datetime.now(), False)
    ]
    assert event.mock_calls == [call.notice("Quote added.")]


@with_frozen_time()
def test_quote_cmd_get_nick_random(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)
    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    quote.add_quote(db, chan, target, sender, msg)
    text = target
    event = MagicMock()
    res = quote.quote(text, sender, chan, db, event)
    assert res == "[1/1] <b\u200bar> Some test quote"
    # assert mock_db.get_data(quote.qtable) == [(chan, target, sender, msg, time.time(), False)]
    assert event.mock_calls == []


@with_frozen_time()
def test_quote_cmd_get_chan_random(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)
    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    quote.add_quote(db, chan, target, sender, msg)
    text = chan
    event = MagicMock()
    res = quote.quote(text, sender, chan, db, event)
    assert res == "[1/1] <b\u200bar> Some test quote"
    assert event.mock_calls == []


@with_frozen_time()
def test_quote_cmd_get_nick_chan_random(mock_db: MockDB) -> None:
    db = mock_db.session()
    mock_db.create_table(quote.Quote)
    chan = "#foo"
    target = "bar"
    sender = "baz"
    msg = "Some test quote"
    quote.add_quote(db, chan, target, sender, msg)
    text = f"{chan} {target}"
    event = MagicMock()
    res = quote.quote(text, sender, chan, db, event)
    assert res == "[1/1] <b\u200bar> Some test quote"
    assert event.mock_calls == []
