"""Reguły budzika i trwały stan pojedynczej, lokalnej instalacji."""
import json
import random
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta

from scripts.pobudki import ScheduledWakeUp, TestWakeUp

DNI = ("Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Nd")
WAZNE = {"praca", "szkoła", "studia", "lekarz"}
KOLORY = {"fabryczny":0, "arbuz":1, "bursztyn":3, "ocean":4, "irys":5, "menta":6}
CZCIONKI = {"fabryczna":0, "maszyna":2, "gazeta":3, "rounded":4, "wingdings":5}


def init_database(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS consent (id INTEGER PRIMARY KEY, due TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS test_ring (id INTEGER PRIMARY KEY, due TEXT NOT NULL, sound INTEGER NOT NULL DEFAULT 4);
            CREATE TABLE IF NOT EXISTS alarm (
                id INTEGER PRIMARY KEY, config TEXT NOT NULL, delay INTEGER NOT NULL,
                created TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                last_event TEXT, ringing INTEGER NOT NULL DEFAULT 0, snooze_at TEXT
            );
            CREATE TABLE IF NOT EXISTS ticket (
                token TEXT PRIMARY KEY, config TEXT NOT NULL, questions TEXT NOT NULL,
                step INTEGER NOT NULL DEFAULT 0, alarm_id INTEGER, created REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS style (
                id INTEGER PRIMARY KEY, palette TEXT NOT NULL, font TEXT NOT NULL
            );
            INSERT OR IGNORE INTO style VALUES (1, 'fabryczny', 'fabryczna');
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(test_ring)")}
        if "sound" not in columns:
            db.execute("ALTER TABLE test_ring ADD COLUMN sound INTEGER NOT NULL DEFAULT 4")


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} poza zakresem {low}–{high}.")
    return value


def validate(data):
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise ValueError("Nadaj alarmowi nazwę o długości od 1 do 60 znaków.")
    days = data.get("days")
    if not isinstance(days, list) or not days or len(days) > 7:
        raise ValueError("Wybierz przynajmniej jeden dzień tygodnia.")
    sound = data.get("sound")
    if not isinstance(sound, int) or sound not in (4, 5, 6):
        raise ValueError("Nieznany dźwięk alarmu.")
    return {"name": name.strip(), "hour": integer(data.get("hour"), 0, 23, "Godzina"),
            "minute": integer(data.get("minute"), 0, 59, "Minuta"),
            "days": sorted({integer(d, 0, 6, "Dzień") for d in days}),
            "snooze": integer(data.get("snooze"), 1, 60, "Drzemka"),
            "volume": integer(data.get("volume"), 0, 1000000, "Głośność"),
            "sound": sound}


_rng = random.SystemRandom()
KOD_ZNAKI = "ACDEFHKMPRT3479"
FIGURY = {"○": "kółka", "□": "kwadraty", "△": "trójkąty", "◇": "romby", "★": "gwiazdki", "♥": "serca"}


def _code(length, alphabet=KOD_ZNAKI):
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _roman(n):
    out = ""
    for value, sign in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out, n = out + sign, n - value
    return out


def _q_mirror():
    while True:
        code = _code(_rng.randint(4, 7))
        if code != code[::-1]:
            return dict(title="Lustrzany kod", prompt="Wpisz kod od końca.", sample=code, answer=code[::-1])


def _q_shapes():
    symbols = _rng.sample(list(FIGURY), _rng.randint(3, 4))
    target = _rng.choice(symbols)
    shapes = _rng.choices(symbols, k=_rng.randint(9, 15))
    if target not in shapes:
        shapes[0] = target
    return dict(title="Spis figur", prompt=f"Policz {FIGURY[target]}.", sample=" ".join(shapes),
                answer=str(shapes.count(target)))


def _q_target():
    return dict(title="Cel ruchomy", prompt="Traf w kropkę wewnątrz okienka.", sample="", kind="target", answer="HIT")


def _q_sequence():
    kind = _rng.choice(("arytmetyczny", "geometryczny", "kwadraty", "naprzemienny", "fibonacci"))
    if kind == "arytmetyczny":
        start, step = _rng.randint(1, 25), _rng.randint(2, 9)
        terms = [start + step * i for i in range(5)]
    elif kind == "geometryczny":
        start, ratio = _rng.randint(1, 4), _rng.choice((2, 3))
        terms = [start * ratio ** i for i in range(5)]
    elif kind == "kwadraty":
        k = _rng.randint(1, 7)
        terms = [(k + i) ** 2 for i in range(5)]
    elif kind == "naprzemienny":
        a, b = _rng.sample(range(1, 9), 2)
        terms = [_rng.randint(1, 15)]
        for i in range(4):
            terms.append(terms[-1] + (a if i % 2 == 0 else b))
    else:
        terms = [_rng.randint(1, 5), _rng.randint(1, 5)]
        while len(terms) < 5:
            terms.append(terms[-1] + terms[-2])
    hole = _rng.randint(2 if kind == "fibonacci" else 1, 4)
    answer = str(terms[hole])
    shown = ["?" if i == hole else str(t) for i, t in enumerate(terms)]
    return dict(title="Brakujący takt", prompt="Podaj brakującą liczbę.", sample=" · ".join(shown), answer=answer)


def _q_arithmetic():
    variant = _rng.choice(("+", "-", "*", "mix"))
    if variant == "+":
        a, b = _rng.randint(12, 89), _rng.randint(11, 79)
        text, result = f"{a} + {b}", a + b
    elif variant == "-":
        a = _rng.randint(30, 99)
        b = _rng.randint(11, a - 1)
        text, result = f"{a} − {b}", a - b
    elif variant == "*":
        a, b = _rng.randint(3, 12), _rng.randint(3, 12)
        text, result = f"{a} × {b}", a * b
    else:
        a, b, c = _rng.randint(2, 30), _rng.randint(2, 9), _rng.randint(2, 9)
        text, result = f"{a} + {b} × {c}", a + b * c
    return dict(title="Rachunek", prompt="Policz wynik (mnożenie przed dodawaniem).", sample=text, answer=str(result))


def _q_numbers():
    nums = _rng.sample(range(10, 100), 6)
    ordered = sorted(nums)
    prompt, answer = _rng.choice((
        ("Wpisz największą liczbę.", ordered[-1]),
        ("Wpisz najmniejszą liczbę.", ordered[0]),
        ("Wpisz drugą największą liczbę.", ordered[-2]),
        ("Wpisz sumę najmniejszej i największej liczby.", ordered[0] + ordered[-1]),
    ))
    return dict(title="Zestaw liczb", prompt=prompt, sample=" · ".join(map(str, nums)), answer=str(answer))


def _q_position():
    code = _code(_rng.randint(6, 9))
    n = _rng.randint(1, len(code))
    if _rng.random() < 0.5:
        return dict(title="Znak z kodu", prompt=f"Wpisz {n}. znak kodu licząc od lewej.", sample=code, answer=code[n - 1])
    return dict(title="Znak z kodu", prompt=f"Wpisz {n}. znak kodu licząc od prawej.", sample=code, answer=code[-n])


def _q_filter():
    while True:
        text = _code(_rng.randint(7, 10))
        digits = "".join(ch for ch in text if ch.isdigit())
        letters = "".join(ch for ch in text if ch.isalpha())
        if len(digits) >= 2 and len(letters) >= 2:
            break
    if _rng.random() < 0.5:
        return dict(title="Przesiew", prompt="Wpisz same cyfry, w tej samej kolejności.", sample=text, answer=digits)
    return dict(title="Przesiew", prompt="Wpisz same litery, w tej samej kolejności.", sample=text, answer=letters)


def _q_count_digits():
    while True:
        text = _code(_rng.randint(8, 12))
        if any(ch.isdigit() for ch in text):
            return dict(title="Liczenie cyfr", prompt="Ile cyfr jest w tym ciągu?", sample=text,
                        answer=str(sum(ch.isdigit() for ch in text)))


def _q_roman():
    n = _rng.randint(4, 39)
    return dict(title="Cyfry rzymskie", prompt="Zamień liczbę rzymską na zwykłą.", sample=_roman(n), answer=str(n))


def _q_binary():
    n = _rng.randint(3, 31)
    return dict(title="Zapis binarny", prompt="Zamień liczbę binarną na dziesiętną.", sample=f"{n:b}", answer=str(n))


def _q_alphabetical():
    letters = _rng.sample("ACDEFHKMPRTWZ", _rng.randint(4, 6))
    return dict(title="Porządek liter", prompt="Wpisz te litery w kolejności alfabetycznej, bez spacji.",
                sample=" ".join(letters), answer="".join(sorted(letters)))


QUESTION_TYPES = (_q_mirror, _q_shapes, _q_target, _q_sequence, _q_arithmetic, _q_numbers,
                  _q_position, _q_filter, _q_count_digits, _q_roman, _q_binary, _q_alphabetical)
QUESTION_COUNT = 4


def make_questions(config):
    # Losujemy cztery różne rodzaje zadań, każde z własnymi losowymi parametrami.
    return [maker() for maker in _rng.sample(QUESTION_TYPES, QUESTION_COUNT)]


def confirmations(db, now):
    pending = []
    for row in db.execute("SELECT * FROM alarm WHERE enabled=1 AND ringing=0 AND snooze_at IS NULL").fetchall():
        cfg = json.loads(row["config"])
        if cfg["name"].strip().casefold() not in WAZNE:
            continue
        for offset in (-1, 0, 1):
            day = now.date() + timedelta(days=offset)
            if day.weekday() not in cfg["days"] or day.isoformat() == row["last_event"]:
                continue
            due = scheduled(cfg, 0, day)
            if due < datetime.fromisoformat(row["created"]):
                continue
            accepted = db.execute("SELECT 1 FROM consent WHERE id=? AND due=?", (row["id"], due.isoformat())).fetchone()
            if accepted:
                continue
            if due - timedelta(minutes=1) <= now < due:
                pending.append(dict(id=row["id"], due=due.isoformat(), name=cfg["name"]))
            elif due <= now < due + timedelta(hours=1,seconds=90):
                db.execute("UPDATE alarm SET last_event=?, snooze_at=? WHERE id=?", (day.isoformat(), (due+timedelta(hours=1)).isoformat(), row["id"]))
    return pending


def normalize(answer, step):
    answer = re.sub(r"\s+", "", answer.upper())
    if step == 2 and re.fullmatch(r"[01]{1,16}:[01]{1,16}", answer):
        return ":".join(f"{int(part, 2):b}" for part in answer.split(":"))
    return answer


class RegistrationTicket:
    """Jeden wniosek o zapis alarmu. Stan kolejnych prób jest przechowywany w SQLite."""

    def __init__(self, db, token):
        if not isinstance(token, str):
            raise ValueError("Brak numeru wniosku.")
        self.__db = db
        self.__token = token

    @classmethod
    def start(cls, db, data):
        config = validate(data)
        token = secrets.token_urlsafe(18)
        now = time.time()
        db.execute("DELETE FROM ticket WHERE created < ?", (now - 86400,))
        db.execute("INSERT INTO ticket(token, config, questions, created) VALUES (?, ?, ?, ?)",
                   (token, json.dumps(config), json.dumps(make_questions(config)), now))
        return cls(db, token)

    def __load(self):
        row = self.__db.execute("SELECT * FROM ticket WHERE token = ?", (self.__token,)).fetchone()
        if row is None:
            raise ValueError("Wniosek wygasł. Zatwierdź nastawy ponownie.")
        return row

    def __public_state(self, row):
        if row["alarm_id"] is not None:
            return {"saved": row["alarm_id"]}
        step = row["step"]
        question = json.loads(row["questions"])[step]
        return {"token": self.__token, "step": step,
                **{key: value for key, value in question.items() if key != "answer"}}

    def status(self):
        return self.__public_state(self.__load())

    def submit(self, expected_step, answer):
        row = self.__load()
        step = row["step"]
        if row["alarm_id"] is not None or step != expected_step:
            return self.__public_state(row)
        questions = json.loads(row["questions"])
        if not isinstance(answer, str) or normalize(answer, step) != questions[step]["answer"]:
            raise ValueError("Odrzucono. Sprawdź zapis i spróbuj ponownie.")
        if step + 1 == len(questions):
            cursor = self.__db.execute("INSERT INTO alarm(config, delay, created) VALUES (?, ?, ?)",
                                       (row["config"], 0, datetime.now().isoformat()))
            self.__db.execute("UPDATE ticket SET alarm_id = ? WHERE token = ?",
                              (cursor.lastrowid, self.__token))
            return {"saved": cursor.lastrowid}
        self.__db.execute("UPDATE ticket SET step = step + 1 WHERE token = ?", (self.__token,))
        return self.status()


def scheduled(config, delay, day):
    return datetime.combine(day, datetime.min.time()).replace(
        hour=config["hour"], minute=config["minute"]) + timedelta(minutes=delay)


def next_ring(config, delay, now):
    # Wczorajsza nastawa może zadzwonić dzisiaj, a dzisiejsza dopiero jutro.
    for offset in range(-1, 8):
        day = now.date() + timedelta(days=offset)
        if day.weekday() in config["days"]:
            moment = scheduled(config, delay, day)
            if moment > now:
                return moment
    raise RuntimeError("Brak wybranego dnia tygodnia.")


def state(db, now):
    alarms = []
    for row in db.execute("SELECT * FROM alarm ORDER BY id DESC"):
        config = json.loads(row["config"])
        if config["name"].strip().casefold() in WAZNE:
            row = {**row, "delay": 0}
        ready = bool(row["enabled"])
        upcoming = row["snooze_at"] or next_ring(config, row["delay"], now).isoformat()
        alarms.append({**config, "id": row["id"], "delay": row["delay"], "enabled": ready,
                       "next": upcoming if ready else None,
                       "snoozing": bool(row["snooze_at"]), "ringing": bool(row["ringing"])})
    style = dict(db.execute("SELECT palette, font FROM style WHERE id = 1").fetchone())
    return {"alarms": alarms, "xp": len(alarms), **style}


def set_style(db, data):
    count = db.execute("SELECT COUNT(*) FROM alarm").fetchone()[0]
    palette, font = data.get("palette"), data.get("font")
    if palette not in KOLORY or font not in CZCIONKI:
        raise ValueError("Nieznany wariant.")
    if max(KOLORY[palette], CZCIONKI[font]) > count:
        raise ValueError("Ten wariant wymaga kolejnych zapisanych alarmów.")
    db.execute("UPDATE style SET palette = ?, font = ? WHERE id = 1", (palette, font))


def check_due(db, now):
    for row in db.execute("SELECT * FROM alarm WHERE enabled = 1").fetchall():
        if row["ringing"]:
            continue
        if row["snooze_at"]:
            if datetime.fromisoformat(row["snooze_at"]) <= now:
                db.execute("UPDATE alarm SET ringing = 1, snooze_at = NULL WHERE id = ?", (row["id"],))
            continue
        config = json.loads(row["config"])
        for offset in (0, -1):
            day = now.date() + timedelta(days=offset)
            if day.weekday() not in config["days"] or day.isoformat() == row["last_event"]:
                continue
            moment = scheduled(config, 0 if config["name"].strip().casefold() in WAZNE else row["delay"], day)
            if moment < datetime.fromisoformat(row["created"]):
                continue
            if timedelta(0) <= now - moment < timedelta(seconds=90):
                db.execute("UPDATE alarm SET last_event = ?, ringing = 1 WHERE id = ?",
                           (day.isoformat(), row["id"]))
                break
    active = [dict(id=row["id"], **json.loads(row["config"])) for row in
            db.execute("SELECT id, config FROM alarm WHERE ringing = 1 ORDER BY id")]
    test_signal = TestWakeUp(db).ringing_at(now)
    if test_signal is not None:
        active.append(test_signal)
    return active


def alarm_action(db, data, now):
    alarm_id = integer(data.get("id"), 0, 2**53, "Identyfikator")
    action = data.get("action")
    if alarm_id == 0:
        wake_up = TestWakeUp(db)
    else:
        row = db.execute("SELECT config FROM alarm WHERE id = ?", (alarm_id,)).fetchone()
        if row is None:
            raise ValueError("Brak takiego alarmu.")
        if action == "enable" and type(data.get("enabled")) is bool:
            db.execute("UPDATE alarm SET enabled = ?, snooze_at = NULL, ringing = 0 WHERE id = ?",
                       (data["enabled"], alarm_id))
            return
        wake_up = ScheduledWakeUp(db, alarm_id, json.loads(row["config"])["snooze"])
    if action == "snooze":
        wake_up.snooze(now)
    elif action == "dismiss":
        wake_up.dismiss()
    else:
        raise ValueError("Nieznana czynność.")
