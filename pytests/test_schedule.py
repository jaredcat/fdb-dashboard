"""Checks of weekly schedules and saved instance settings."""

import datetime
import json
import os
from pathlib import Path
from typing import Any
from unittest import mock

from test_admin import Managed
from test_dashboard import Base

from fdb_dashboard import admin, config, core, schedule

SETTINGS = "/api/admin/settings"
SCHEDULE = "/api/admin/schedule"


def body(**changes: object) -> dict[str, Any]:
    values: dict[str, Any] = {
        "fdb_enabled": True,
        "weekday": 0,
        "time": "09:00",
        "limit": 20,
        "auto_send": False,
        "digest_enabled": True,
        "digest_delay_hours": 48,
        "digest_weekday": 2,
        "digest_time": "09:00",
    }
    values.update(changes)
    return values


class PersonSchedule(Base):
    def setUp(self) -> None:
        super().setUp()
        os.environ["FDB_DASHBOARD_DEMO"] = "0"
        self.start()
        self.cookie = self.login()

    def test_defaults_and_save(self) -> None:
        path = "/api/people/john/schedule"
        self.assertEqual(self.request(path)[0], 401)
        status, shown, _ = self.request(path, cookie=self.cookie)
        self.assertEqual(status, 200, shown)
        self.assertFalse(shown["fdb_enabled"])
        self.assertFalse(shown["auto_send"])
        self.assertTrue(shown["digest_enabled"])
        self.assertEqual(shown["digest_delay_hours"], 48)
        self.assertFalse(shown["scheduled"])
        saved = self.request(path, body(), self.cookie)[1]
        self.assertTrue(saved["fdb_enabled"])
        self.assertTrue(saved["scheduled"])
        self.assertFalse(saved["auto_send"])
        self.assertEqual(
            self.request(path, {**body(), "auto_send": True}, self.cookie)[1]["auto_send"], True
        )
        self.assertEqual(self.request(path, {**body(), "time": "9:00"}, self.cookie)[0], 400)
        self.assertEqual(self.request(path, {**body(), "limit": 0}, self.cookie)[0], 400)
        self.assertEqual(self.request("/api/people/sam/schedule", cookie=self.cookie)[0], 404)

    def test_due_and_delay(self) -> None:
        monday = datetime.datetime(2026, 12, 28, 10, 0).astimezone()
        data = {**schedule.DEFAULTS, **body(), "last_fdb_run": None, "since": 0}
        self.assertEqual(monday.weekday(), 0)
        self.assertTrue(schedule.fdb_due(data, monday))
        data["since"] = monday.timestamp()
        self.assertFalse(schedule.fdb_due(data, monday))
        data["since"] = 0
        data["last_fdb_run"] = monday.timestamp()
        self.assertFalse(schedule.fdb_due(data, monday))
        self.assertFalse(schedule.digest_due(data, monday))
        later = monday + datetime.timedelta(hours=48)
        self.assertTrue(schedule.digest_due(data, later))
        data["last_digest"] = later.timestamp()
        self.assertFalse(schedule.digest_due(data, later))
        data["fdb_enabled"] = False
        data["digest_weekday"] = 0
        data["digest_time"] = "09:00"
        data["last_digest"] = None
        self.assertTrue(schedule.digest_due(data, monday))


class Tick(Base):
    def setUp(self) -> None:
        super().setUp()
        os.environ["FDB_DASHBOARD_DEMO"] = "0"

    def test_prepare_only_and_auto_send(self) -> None:
        home = self.people["john"]["home"]
        now = datetime.datetime.now().astimezone()
        due = body(weekday=now.weekday(), time="00:00")
        with core.person(home):
            schedule.save({**schedule.DEFAULTS, **due, "since": 0})
            with (
                mock.patch.object(schedule.tracker, "routine") as routine,
                mock.patch.object(schedule.tracker, "send_all") as send_all,
                mock.patch.object(schedule.mailbox, "ready_to_send", return_value=True),
                mock.patch.object(schedule.digest, "connect"),
                mock.patch.object(schedule.digest, "scan_mailbox"),
            ):
                routine.return_value = {}
                schedule.tick()
                routine.assert_called_once()
                self.assertFalse(routine.call_args.kwargs["send"])
                send_all.assert_not_called()
                self.assertIsNotNone(schedule.load()["last_fdb_run"])
                schedule.tick()
                routine.assert_called_once()
                schedule.save(
                    {**schedule.load(), "last_fdb_run": None, "auto_send": True, "since": 0}
                )
                schedule.tick()
                send_all.assert_called_once()
                self.assertTrue(send_all.call_args.kwargs["scheduled"])

    def test_missing_file_does_nothing(self) -> None:
        with core.person(self.people["john"]["home"]):
            with mock.patch.object(schedule.tracker, "routine") as routine:
                schedule.tick()
                routine.assert_not_called()
            self.assertFalse((Path(self.people["john"]["home"]) / "schedule.json").exists())


class AdminSchedule(Managed):
    def test_admin_schedule_and_settings(self) -> None:
        cookie = self.bootstrap()
        self.assertEqual(self.create(cookie, "robin", users=["owner"])[0], 200)
        home = Path(self.data) / "robin"
        home.mkdir(exist_ok=True)
        (home / "state.json").write_text("{}")
        status, shown, _ = self.request(f"{SCHEDULE}?slug=robin", cookie=cookie)
        self.assertEqual(status, 200, shown)
        admin_body = {key: value for key, value in body().items() if key != "auto_send"}
        status, saved, _ = self.request(SCHEDULE, {"slug": "robin", **admin_body}, cookie)
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["fdb_enabled"])
        self.assertFalse(saved["auto_send"])
        self.assertEqual(
            self.request(SCHEDULE, {"slug": "robin", **body(), "auto_send": True}, cookie)[0],
            400,
        )
        people = self.request("/api/admin/people", cookie=cookie)[1]
        robin = next(person for person in people["people"] if person["slug"] == "robin")
        self.assertTrue(robin["schedule"]["fdb_enabled"])
        self.assertNotIn("state", json.dumps(robin))

        settings = self.request(SETTINGS, cookie=cookie)[1]
        self.assertEqual(settings["refresh_seconds"]["value"], 1800)
        self.assertFalse(settings["url"]["managed"])
        saved_settings = self.request(
            SETTINGS,
            {
                "url": "https://dashboard.example.com",
                "refresh_seconds": 600,
                "allow_private_mail": True,
                "prompt_public_url": "https://prompt.example.com",
                "ntfy_url": "https://ntfy.example.com",
                "ntfy_topic": "fdb",
                "ntfy_token": "secret-token",
            },
            cookie,
        )[1]
        self.assertEqual(saved_settings["url"]["value"], "https://dashboard.example.com")
        self.assertEqual(saved_settings["refresh_seconds"]["value"], 600)
        self.assertTrue(saved_settings["allow_private_mail"]["value"])
        self.assertTrue(saved_settings["prompt_ready"])
        self.assertTrue(saved_settings["prompt_public_url"]["managed"])
        self.assertTrue(saved_settings["ntfy_token_set"])
        self.assertNotIn("secret-token", json.dumps(saved_settings))
        self.assertNotIn("prompt_token", json.dumps(saved_settings))
        self.assertEqual(config.public_url(), "https://dashboard.example.com")
        self.assertEqual(config.refresh_seconds(), 600)

        os.environ["FDB_DASHBOARD_URL"] = "https://env.example.com"
        managed = self.request(SETTINGS, cookie=cookie)[1]
        self.assertTrue(managed["url"]["managed"])
        self.assertEqual(managed["url"]["value"], "https://env.example.com")
        refused = self.request(
            SETTINGS,
            {
                "url": "https://other.example.com",
                "refresh_seconds": 600,
                "allow_private_mail": True,
                "prompt_public_url": "https://prompt.example.com",
                "ntfy_url": "https://ntfy.example.com",
                "ntfy_topic": "fdb",
                "ntfy_token": "",
            },
            cookie,
        )
        self.assertEqual(refused[0], 409)

        self.assertEqual(self.request(SETTINGS, cookie="")[0], 401)
        self.assertTrue(admin.settings()["ntfy_token_set"])
        os.environ.pop("PROMPT_TOKEN", None)
        os.environ.pop("PROMPT_PUBLIC_URL", None)
        os.environ.pop("FDB_DASHBOARD_URL", None)
        generated = self.request(
            SETTINGS,
            {
                "url": "https://dashboard.example.com",
                "refresh_seconds": 600,
                "allow_private_mail": True,
                "prompt_public_url": "https://prompt.example.com",
                "ntfy_url": "https://ntfy.example.com",
                "ntfy_topic": "fdb",
                "ntfy_token": "",
            },
            cookie,
        )[1]
        self.assertTrue(generated["prompt_ready"])
        self.assertTrue(self.saved("instance.json")["settings"]["prompt_token"])
        self.assertNotIn("prompt_token", json.dumps(generated))


class LiveUrl(Managed):
    def test_saved_url_without_restart(self) -> None:
        cookie = self.bootstrap()
        status, saved, _ = self.request(
            SETTINGS,
            {
                "url": "https://dashboard.example.com",
                "refresh_seconds": 1800,
                "allow_private_mail": False,
                "prompt_public_url": "https://prompt.example.com",
                "ntfy_url": "",
                "ntfy_topic": "",
                "ntfy_token": "",
            },
            cookie,
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(self.app.auth.public, "https://dashboard.example.com")
        clients = self.request("/api/admin/oauth-client", cookie=cookie)[1]
        self.assertTrue(clients["gmail"]["redirect"].startswith("https://dashboard.example.com/"))
