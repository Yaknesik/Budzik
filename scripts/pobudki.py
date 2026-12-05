"""Reakcje zwykłej i testowej pobudki na drzemkę i wyłączenie."""
from abc import ABC, abstractmethod
from datetime import datetime, timedelta


class WakeUp(ABC):
    """Obsługuje bieżącą pobudkę w transakcji przekazanej przez serwer."""

    def __init__(self, db, snooze_minutes):
        self._db = db
        self.__snooze_duration = timedelta(minutes=snooze_minutes)

    def snooze(self, now):
        self._finish(next_signal=now + self.__snooze_duration)

    def dismiss(self):
        self._finish(next_signal=None)

    @abstractmethod
    def _finish(self, next_signal):
        """Zakończ sygnał i opcjonalnie ustaw termin po drzemce."""
        raise NotImplementedError


class ScheduledWakeUp(WakeUp):
    def __init__(self, db, alarm_id, snooze_minutes):
        super().__init__(db, snooze_minutes)
        self.__alarm_id = alarm_id

    def _finish(self, next_signal):
        due = next_signal.isoformat() if next_signal is not None else None
        self._db.execute(
            "UPDATE alarm SET ringing = 0, snooze_at = ? WHERE id = ? AND ringing = 1",
            (due, self.__alarm_id),
        )


class TestWakeUp(WakeUp):
    SNOOZE_MINUTES = 1

    def __init__(self, db):
        super().__init__(db, self.SNOOZE_MINUTES)

    def trigger(self, now, sound=4):
        if type(sound) is not int or sound not in (4, 5, 6):
            raise ValueError("Nieznany dźwięk alarmu.")
        self._db.execute(
            "INSERT OR REPLACE INTO test_ring(id, due, sound) VALUES (1, ?, ?)",
            (now.isoformat(), sound),
        )

    def ringing_at(self, now):
        row = self._db.execute("SELECT due, sound FROM test_ring WHERE id = 1").fetchone()
        if row is None:
            return None
        due = datetime.fromisoformat(row["due"])
        if due > now:
            return None
        return dict(id=0, name="Próba sygnału", hour=due.hour, minute=due.minute,
                    volume=600000, snooze=self.SNOOZE_MINUTES, sound=row["sound"])

    def _finish(self, next_signal):
        if next_signal is None:
            self._db.execute("DELETE FROM test_ring WHERE id = 1")
        else:
            self._db.execute("UPDATE test_ring SET due = ? WHERE id = 1", (next_signal.isoformat(),))
