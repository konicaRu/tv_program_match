from datetime import datetime, timedelta, timezone
import unittest
from unittest import mock

import json
from pathlib import Path

from collectors.notify import ensure_private, is_quiet, plan_messages, send, send_all


MSK = timezone(timedelta(hours=3))


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=MSK)


def utc(text):
    return at(text).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def broadcast(start, channel="Матч ТВ", kind="live", platform="MATCH", end=None):
    return {"broadcast_id": f"{platform}-{channel}-{start}", "platform": platform, "channel": channel,
            "type": kind, "start_utc": utc(start), "end_utc": utc(end) if end else None}


def event(title, *broadcasts, discipline="Спринт", gender="men", kind="race"):
    return {"event_id": title, "kind": kind, "title": title, "competition": title.split(".")[0],
            "discipline": discipline, "gender": gender, "category": "russian", "broadcasts": list(broadcasts)}


SCHEDULE = {"events": [
    event("Кубок Содружества. Спринт",
          broadcast("2026-11-28 07:45"), broadcast("2026-11-28 07:45", "Матч Арена"),
          broadcast("2026-11-28 20:50", "Матч Страна", "replay")),
    event("Кубок мира. Эстафета", broadcast("2026-11-28 15:10", "Okko", "unknown", "OKKO"),
          discipline="Одиночная смешанная эстафета", gender="mixed"),
    event("Кубок мира. Спринт", broadcast("2026-11-28 17:15", "Okko", "unknown", "OKKO")),
    event("Биатлон с Дмитрием Губерниевым", broadcast("2026-11-29 09:45"), broadcast("2026-11-29 09:45", "Матч Арена"),
          discipline=None, gender=None, kind="show"),
], "unmatched": []}


class DigestTests(unittest.TestCase):
    def test_nothing_before_ten(self):
        messages, state = plan_messages(SCHEDULE, {}, at("2026-11-28 09:55"))
        self.assertEqual((messages, state), ([], {}))

    def test_morning_digest_lists_the_rest_of_the_day_once(self):
        messages, state = plan_messages(SCHEDULE, {}, at("2026-11-28 10:05"))
        self.assertEqual(len(messages), 1)
        digest = messages[0]
        self.assertTrue(digest.startswith("📺 Биатлон сегодня, суббота, 28 ноября"))
        self.assertIn("15:10 — Одиночная смешанная эстафета · Кубок мира — Okko", digest)
        self.assertIn("20:50 — Спринт · Мужчины · Кубок Содружества — Матч Страна (повтор)", digest)
        self.assertNotIn("07:45", digest)
        again, _ = plan_messages(SCHEDULE, state, at("2026-11-28 10:15"))
        self.assertEqual(again, [])

    def test_a_day_without_airings_sends_no_digest(self):
        empty = {"events": [], "unmatched": []}
        messages, state = plan_messages(empty, {}, at("2026-11-30 10:05"))
        self.assertEqual(messages, [])
        self.assertEqual(state["digest"], "2026-11-30")


class ReminderTests(unittest.TestCase):
    def setUp(self):
        _, self.state = plan_messages(SCHEDULE, {}, at("2026-11-28 10:05"))

    def test_reminds_about_45_minutes_before_and_only_once(self):
        early, state = plan_messages(SCHEDULE, self.state, at("2026-11-28 14:20"))
        self.assertEqual(early, [])
        messages, state = plan_messages(SCHEDULE, state, at("2026-11-28 14:30"))
        self.assertEqual(messages, ["⏰ Через 40 мин, в 15:10 МСК\nОдиночная смешанная эстафета · Кубок мира\nOkko"])
        later, _ = plan_messages(SCHEDULE, state, at("2026-11-28 14:40"))
        self.assertEqual(later, [])

    def test_a_late_run_still_reminds_before_the_start_but_not_after(self):
        messages, state = plan_messages(SCHEDULE, self.state, at("2026-11-28 15:02"))
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("⏰ Через 8 мин, в 15:10 МСК"))
        missed, _ = plan_messages(SCHEDULE, self.state, at("2026-11-28 15:11"))
        self.assertEqual(missed, [])

    def test_no_reminders_for_replays(self):
        messages, _ = plan_messages(SCHEDULE, self.state, at("2026-11-28 20:20"))
        self.assertEqual([text for text in messages if text.startswith("⏰")], [])

    def test_simultaneous_channels_share_one_reminder(self):
        show = {"events": [event("Биатлон с Дмитрием Губерниевым", broadcast("2026-11-29 10:40"),
                                 broadcast("2026-11-29 10:40", "Матч Арена"), discipline=None, gender=None, kind="show")]}
        messages, _ = plan_messages(show, {"digest": "2026-11-29"}, at("2026-11-29 10:05"))
        self.assertEqual(messages, ["⏰ Через 35 мин, в 10:40 МСК\nБиатлон с Дмитрием Губерниевым\nМатч ТВ, Матч Арена"])

    def test_old_reminders_are_forgotten(self):
        _, state = plan_messages(SCHEDULE, self.state, at("2026-11-28 14:30"))
        _, state = plan_messages(SCHEDULE, state, at("2026-11-30 10:00"))
        self.assertEqual(state["sent"], {})


SEASON = json.loads((Path(__file__).parent.parent / "e2e" / "fixtures" / "ibu" / "season.json").read_text(encoding="utf-8"))
WEEK = {"events": [
    event("Альфа-Банк Кубок Содружества. Спринт", broadcast("2026-12-05 07:45"), broadcast("2026-12-05 20:50", "Матч Страна", "replay")),
    event("Кубок мира. Спринт", broadcast("2026-12-04 13:25", "Okko", "unknown", "OKKO"), gender="women"),
    event("Биатлон с Дмитрием Губерниевым", broadcast("2026-12-06 09:45"), discipline=None, gender=None, kind="show"),
], "unmatched": []}


class WeeklyTests(unittest.TestCase):
    def test_tuesday_lists_the_week_by_competition_with_where_to_watch(self):
        messages, state = plan_messages(WEEK, {}, at("2026-12-01 10:05"), SEASON)
        weekly = messages[0]
        self.assertTrue(weekly.startswith("🏁 Биатлон на этой неделе, 1–6 декабря (МСК)"))
        self.assertIn("Кубок мира · Hochfilzen (AUT)", weekly)
        self.assertIn("пт 4.12 13:25 — Спринт · Женщины · 7.5 км — Okko", weekly)
        self.assertIn("пт 4.12 16:15 — Спринт · Мужчины · 10 км — трансляция пока не объявлена", weekly)
        self.assertIn("Альфа-Банк Кубок Содружества\nсб 5.12 07:45 — Спринт · Мужчины — Матч ТВ", weekly)
        self.assertNotIn("Губерниев", weekly)
        self.assertIn("Всего гонок: 7", weekly)
        again, _ = plan_messages(WEEK, state, at("2026-12-01 12:00"), SEASON)
        self.assertEqual([text for text in again if text.startswith("🏁")], [])

    def test_only_on_tuesday(self):
        messages, _ = plan_messages(WEEK, {}, at("2026-12-02 10:05"), SEASON)
        self.assertEqual([text for text in messages if text.startswith("🏁")], [])


class EveTests(unittest.TestCase):
    def test_tomorrow_at_seven_pm_once(self):
        _, state = plan_messages(WEEK, {}, at("2026-12-04 10:05"), SEASON)
        before, state = plan_messages(WEEK, state, at("2026-12-04 18:55"), SEASON)
        self.assertEqual([text for text in before if text.startswith("🗓")], [])
        messages, state = plan_messages(WEEK, state, at("2026-12-04 19:05"), SEASON)
        self.assertEqual(messages, [
            "🗓 Завтра, суббота, 5 декабря (МСК)\n\n"
            "07:45 — Спринт · Мужчины · Альфа-Банк Кубок Содружества — Матч ТВ\n"
            "20:50 — Спринт · Мужчины · Альфа-Банк Кубок Содружества — Матч Страна (повтор)\n\n"
            "https://konicaru.github.io/tv_program_match/"
        ])
        again, _ = plan_messages(WEEK, state, at("2026-12-04 19:15"), SEASON)
        self.assertEqual(again, [])

    def test_no_message_when_tomorrow_is_empty(self):
        _, state = plan_messages(WEEK, {}, at("2026-12-06 10:05"), SEASON)
        messages, _ = plan_messages(WEEK, state, at("2026-12-06 19:05"), SEASON)
        self.assertEqual([text for text in messages if text.startswith("🗓")], [])


class QuietHoursTests(unittest.TestCase):
    def test_messages_go_out_only_from_ten_to_twenty_one(self):
        quiet = {"00:30": True, "09:59": True, "10:00": False, "20:59": False, "21:00": True, "23:59": True}
        for clock, expected in quiet.items():
            with self.subTest(clock=clock):
                self.assertEqual(is_quiet(at(f"2026-12-23 {clock}")), expected)

    def test_a_late_evening_run_sends_nothing_and_remembers_nothing(self):
        self.assertEqual(plan_messages(WEEK, {}, at("2026-12-04 23:03"), SEASON), ([], {}))

    def test_send_itself_refuses_at_night_unless_the_user_asked(self):
        with mock.patch("collectors.notify.telegram") as call, mock.patch("collectors.notify.is_quiet", return_value=True):
            send("token", "1", "сбой")
            call.assert_not_called()
            send("token", "1", "проверка", asked=True)
            call.assert_called_once()


class SendAllTests(unittest.TestCase):
    def test_a_refused_message_does_not_stop_the_rest_and_is_reported(self):
        delivered = []

        def deliver(text):
            if text == "b":
                raise SystemExit("Telegram отказал: HTTP 429")
            delivered.append(text)

        with self.assertRaises(SystemExit) as stop:
            send_all(["a", "b", "c"], deliver)
        self.assertEqual(delivered, ["a", "c"])
        self.assertIn("429", str(stop.exception))


class PrivateChatTests(unittest.TestCase):
    def test_refuses_a_channel(self):
        call = lambda token, method, params: {"id": -1001234567890, "type": "channel", "title": "Формула-1"}
        with self.assertRaises(SystemExit) as stop:
            ensure_private("token", "-1001234567890", call)
        self.assertIn("канал «Формула-1»", str(stop.exception))

    def test_refuses_a_group(self):
        call = lambda token, method, params: {"type": "supergroup", "title": "Чат"}
        with self.assertRaises(SystemExit):
            ensure_private("token", "-100777", call)

    def test_allows_the_private_chat(self):
        calls = []
        ensure_private("token", "123456789", lambda token, method, params: calls.append((method, params)) or {"type": "private"})
        self.assertEqual(calls, [("getChat", {"chat_id": "123456789"})])


if __name__ == "__main__":
    unittest.main()
