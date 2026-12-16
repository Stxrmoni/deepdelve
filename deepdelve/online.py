"""Online co-op: two players, two computers, the Deep Delve server as the relay.

Both computers run the real game from the same seed; only each player's pick
(one character per round) crosses the network, as append-only records in the
`rooms` and `room_events` collections. If either player leaves, the run ends.
"""

from __future__ import annotations

import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from . import leaderboard
from .runlog import daily_seed

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 5
PICK_ACTIONS = "hjklyubn.p"
MODES = ("coop", "chained")

TIMEOUT = 5
POLL_EVERY = 1.0       # seconds between checks for news
PING_EVERY = 10.0      # seconds between "still here" pings
PARTNER_TIMEOUT = 60.0  # no word from the partner for this long: they're gone

MSG_LEFT = "Your partner left. Run ended."
MSG_LOST = "Connection lost. Run ended."
MSG_OFFLINE = "Couldn't reach the server. Check your internet."


class RoomError(Exception):
    """Bad code, room full, server problem. str() is fit to show the player."""


class PartnerLeft(Exception):
    """The partner left or timed out. str() is fit to show the player."""


class _Transient(Exception):
    """A network problem or busy server that may clear up by itself."""


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalise_code(code: str) -> str:
    return "".join(ch for ch in str(code).upper() if ch not in "- \t")


def _valid_code(code: str) -> bool:
    return len(code) == CODE_LENGTH and set(code) <= set(CODE_ALPHABET)


def _send(req, opener):
    """Run a request, returning decoded JSON ({} for an empty reply).

    Raises urllib.error.HTTPError for refusals (other than 429) and _Transient for
    everything else (no connection, timeout, busy server, garbled reply)."""
    try:
        with opener(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            raise _Transient from e
        raise
    except Exception as e:
        raise _Transient from e
    try:
        data = json.loads(raw) if raw else {}
    except (ValueError, TypeError) as e:
        raise _Transient from e
    return data if isinstance(data, dict) else {}


def _post(url, collection, body, opener) -> dict:
    req = urllib.request.Request(
        url.rstrip("/") + f"/api/collections/{collection}/records",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return _send(req, opener)


def _get(url, collection, params, opener) -> list[dict]:
    req = urllib.request.Request(
        url.rstrip("/") + f"/api/collections/{collection}/records?" + urllib.parse.urlencode(params),
        method="GET",
    )
    items = _send(req, opener).get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _events(url, code, opener, extra_filter="", created_from="") -> list[dict]:
    flt = f"room='{code}'" + (f" && {extra_filter}" if extra_filter else "")
    if created_from:
        flt += f" && created>='{created_from}'"
    return _get(url, "room_events", {"room": code, "filter": flt, "sort": "created",
                                     "perPage": 200}, opener)


def _resolve_url(url):
    return leaderboard.server_url() if url is None else url


class Room:
    """One end of a two-player room. Build with create_room() or join_room()."""

    def __init__(self, code, seed, mode, daily_date, slot, names, url, opener,
                 clock=time.monotonic, sleep=time.sleep):
        self.code = code
        self.seed = seed
        self.mode = mode
        self.daily_date = daily_date
        self.slot = slot
        self.names = list(names)
        self._url = url
        self._opener = opener
        self._clock = clock
        self._sleep = sleep
        self._picks: dict[int, str] = {}
        self._seen: set[str] = set()
        self._created_from = ""
        self._join_id = ""          # host: id of the join event it accepted
        self._left = False          # the partner left
        self._heard = clock()       # last time the partner did anything
        self._sent = clock()        # last time we posted anything
        self._last_failed = False

    # ------------------------------------------------------------- plumbing

    def _post_event(self, kind, round_=0, action="", name="") -> dict:
        rec = _post(self._url, "room_events",
                    {"room": self.code, "slot": self.slot, "kind": kind, "round": round_,
                     "action": action, "name": name}, self._opener)
        self._sent = self._clock()
        return rec

    def _poll(self) -> None:
        """Read the partner's new events. Network trouble is remembered, not raised."""
        try:
            items = _events(self._url, self.code, self._opener, f"slot={1 - self.slot}",
                            self._created_from)
        except (_Transient, urllib.error.HTTPError):
            self._last_failed = True
            return
        self._last_failed = False
        for ev in items:
            ev_id = str(ev.get("id", ""))
            created = str(ev.get("created", ""))
            if created > self._created_from:
                self._created_from = created
            if ev_id in self._seen or ev.get("slot") != 1 - self.slot:
                continue
            self._seen.add(ev_id)
            self._heard = self._clock()
            kind = ev.get("kind")
            if kind == "leave":
                self._left = True
            elif kind == "join" and self.slot == 0:
                if not self._join_id:
                    self._join_id = ev_id
                    self.names[1] = str(ev.get("name", ""))
                # a later join is somebody else knocking on a full room: ignored
            elif kind == "pick":
                r, a = ev.get("round"), ev.get("action")
                if isinstance(r, int) and isinstance(a, str) and len(a) == 1 \
                        and a in PICK_ACTIONS:
                    self._picks.setdefault(r, a)  # the first pick for a round stands

    def _check_gone(self) -> None:
        if self._left:
            raise PartnerLeft(MSG_LEFT)
        if self._clock() - self._heard >= PARTNER_TIMEOUT:
            self._left = True
            raise PartnerLeft(MSG_LOST if self._last_failed else MSG_LEFT)

    def _tick(self, tick) -> None:
        if tick is not None and tick() is False:
            raise PartnerLeft("You left. Run ended.")

    # ------------------------------------------------------------ public API

    def ping(self) -> None:
        """Say we're still here. Posts at most every PING_EVERY seconds; never raises."""
        if self._clock() - self._sent < PING_EVERY:
            return
        try:
            self._post_event("ping")
        except Exception:
            self._sent = self._clock()  # don't hammer a struggling server

    def wait_for_guest(self, tick=None) -> str:
        """Host: block until somebody joins. Returns their name."""
        failing_since = None
        while True:
            self.ping()
            self._poll()
            if self._join_id:
                self._heard = self._clock()
                return self.names[1]
            if self._last_failed:
                failing_since = self._clock() if failing_since is None else failing_since
                if self._clock() - failing_since >= PARTNER_TIMEOUT:
                    raise RoomError(MSG_OFFLINE)
            else:
                failing_since = None
            self._tick(tick)
            self._sleep(POLL_EVERY)

    def send_pick(self, round, action: str) -> None:
        """Post my pick for a round. Retries a bad connection for the partner window."""
        if not isinstance(action, str) or len(action) != 1 or action not in PICK_ACTIONS:
            raise ValueError(f"not an action: {action!r}")
        started = self._clock()
        while True:
            try:
                self._post_event("pick", round, action)
                return
            except (_Transient, urllib.error.HTTPError):
                if self._clock() - started >= PARTNER_TIMEOUT:
                    self._left = True
                    raise PartnerLeft(MSG_LOST) from None
                self._sleep(POLL_EVERY)

    def wait_pick(self, round, tick=None) -> str:
        """The partner's pick for this round. Raises PartnerLeft if they go."""
        # We may have just spent a long time thinking: the silence so far is ours.
        self._heard = max(self._heard, self._clock())
        while True:
            self.ping()
            self._poll()
            if self._left:
                raise PartnerLeft(MSG_LEFT)
            if round in self._picks:
                return self._picks[round]
            self._check_gone()
            self._tick(tick)
            self._sleep(POLL_EVERY)

    def check(self) -> None:
        """Look for news without waiting for a pick: raises PartnerLeft if the partner
        left or has been silent too long. Call it whenever we aren't reading anyway."""
        self.ping()
        self._poll()
        self._check_gone()

    def leave(self) -> None:
        """Tell the partner we're going. Best effort, never raises."""
        try:
            self._post_event("leave")
        except Exception:
            pass


def create_room(name, mode, daily_date=None, url=None, opener=urllib.request.urlopen,
                clock=time.monotonic, sleep=time.sleep) -> Room:
    """Host a new room (slot 0)."""
    url = _resolve_url(url)
    if not url:
        raise RoomError("Online play isn't set up yet.")
    if not leaderboard.valid_name(name):
        raise RoomError("That name isn't allowed.")
    if mode not in MODES:
        raise RoomError("Unknown game mode.")
    if daily_date:
        try:
            seed = daily_seed(date.fromisoformat(daily_date))
        except ValueError:
            raise RoomError("That daily date isn't valid.") from None
    else:
        daily_date = None
        seed = secrets.randbits(32)
    for _ in range(5):
        code = new_code()
        try:
            _post(url, "rooms", {"code": code, "seed": seed, "mode": mode,
                                 "daily_date": daily_date or "", "host": name}, opener)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                continue  # most likely the code is taken: draw another
            raise RoomError("The server refused that room. Try again in a minute.") from None
        except _Transient:
            raise RoomError(MSG_OFFLINE) from None
        return Room(code, seed, mode, daily_date, 0, [name, ""], url, opener, clock, sleep)
    raise RoomError("Couldn't make a room. Try again in a minute.")


def join_room(code, name, url=None, opener=urllib.request.urlopen,
              clock=time.monotonic, sleep=time.sleep) -> Room:
    """Join a host's room by its code (slot 1)."""
    url = _resolve_url(url)
    if not url:
        raise RoomError("Online play isn't set up yet.")
    if not leaderboard.valid_name(name):
        raise RoomError("That name isn't allowed.")
    code = normalise_code(code)
    if not _valid_code(code):
        raise RoomError("No room with that code.")
    try:
        rooms = _get(url, "rooms", {"code": code, "filter": f"code='{code}'"}, opener)
        rec = next((r for r in rooms if r.get("code") == code), None)
        if rec is None:
            raise RoomError("No room with that code.")
        if rec.get("mode") not in MODES or not isinstance(rec.get("seed"), (int, float)):
            raise RoomError("That room is broken. Ask your partner to make a new one.")
        host = str(rec.get("host", ""))
        if name.lower() == host.lower():
            raise RoomError("Pick a different name from the host.")
        if rec.get("daily_date"):
            try:
                ok = rec["seed"] == daily_seed(date.fromisoformat(str(rec["daily_date"])))
            except ValueError:
                ok = False
            if not ok:
                raise RoomError("That room is not valid.")
        if _events(url, code, opener, "kind='leave' && slot=0"):
            raise RoomError("That room is closed.")
        joins = _events(url, code, opener, "kind='join' && slot=1")
        if joins:
            if joins[0].get("name") != name:
                raise RoomError("That room is full.")
            # our own join, whose reply was lost: carry on as that guest
        else:
            try:
                mine = _post(url, "room_events", {"room": code, "slot": 1, "kind": "join",
                                                  "round": 0, "action": "", "name": name},
                             opener)
            except urllib.error.HTTPError as e:
                if e.code == 400:  # somebody else's join got in first
                    raise RoomError("That room is full.") from None
                raise
            # Two people may have knocked at once: the earliest join wins.
            joins = _events(url, code, opener, "kind='join' && slot=1")
            if joins and mine.get("id") and joins[0].get("id") != mine.get("id"):
                raise RoomError("That room is full.")
    except urllib.error.HTTPError:
        raise RoomError("The server refused that. Try again in a minute.") from None
    except _Transient:
        raise RoomError(MSG_OFFLINE) from None
    room = Room(code, int(rec["seed"]), rec["mode"], rec.get("daily_date") or None, 1,
                [str(rec.get("host", "")), name], url, opener, clock, sleep)
    room._sent = clock()
    return room
