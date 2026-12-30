"""Exercise the Discord course menus without using a Discord or Moodle account."""

import logging
import runpy
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from nextcord.ui import Button, Select


class CourseSelectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "courses.sqlite3"
        project = Path(__file__).resolve().parents[1]
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript((project / "Database/tables.sql").read_text())
            connection.executemany(
                "INSERT INTO Courses VALUES (?, ?, '')",
                ((course_id, f"Course {course_id}") for course_id in range(1, 28)),
            )
            connection.execute(
                "INSERT INTO Files (courseID, Filename, Size, TimeModified, URL)"
                " VALUES (27, 'Archived file', 1, 0, 'https://example.com/file')"
            )
            connection.execute(
                "INSERT INTO Discussions (ID, courseID, Name, URL, TimeModified, Message)"
                " VALUES (1, 27, 'Archived discussion', 'https://example.com/discussion', 0, '')"
            )
            connection.commit()

        config = Mock(
            SQLITE_DB_PATH=str(self.database),
            DOWNLOAD_FILES=False,
            DOMAIN="example.com",
            UPDATE_MINUTES=1,
            BOT_TOKEN="unused",
            FILES_PER_PAGE=5,
            DISCUSSIONS_PER_PAGE=5,
            FILE_EMBED_COLOR=0,
            DISCUSSION_EMBED_COLOR=0,
        )
        with (
            patch.object(sys, "argv", [str(project / "bot.py")]),
            patch("utils.config.Config", return_value=config),
            patch(
                "utils.loggingUtils.prepare_logger",
                return_value=logging.getLogger(__name__),
            ),
            patch("socket.gethostbyname", return_value="127.0.0.1"),
            patch("nextcord.ext.commands.Bot.run"),
            patch("nextcord.ext.tasks.Loop.start"),
        ):
            self.bot = runpy.run_path(str(project / "bot.py"))

    async def test_courses_after_discord_limit_are_selectable(self):
        for class_name, expected in (
            ("filesView", "Archived file"),
            ("discussionsView", "Archived discussion"),
        ):
            with self.subTest(menu=class_name):
                view = self.bot[class_name]()
                interaction = SimpleNamespace(
                    user="test user", response=SimpleNamespace(edit_message=AsyncMock())
                )
                select = next(
                    item for item in view.children if isinstance(item, Select)
                )
                self.assertEqual(len(select.options), 25)
                buttons = {
                    item.label: item
                    for item in view.children
                    if isinstance(item, Button)
                }
                self.assertIn(
                    "Next courses", buttons, "courses after #25 are unreachable"
                )
                next_page = buttons["Next courses"]
                previous_page = buttons["Previous courses"]
                self.assertTrue(previous_page.disabled)

                await next_page.callback(interaction)
                self.assertEqual(
                    [option.value for option in select.options], ["26", "27"]
                )
                self.assertTrue(next_page.disabled)
                self.assertFalse(previous_page.disabled)
                interaction.response.edit_message.assert_awaited_once_with(view=view)

                view.currentPage = 3  # A previous course had more content pages.
                with patch.object(
                    Select, "values", new_callable=PropertyMock, return_value=["27"]
                ):
                    await select.callback(interaction)
                embed = interaction.response.edit_message.await_args.kwargs["embed"]
                self.assertEqual(embed.title, "**Page 1/1**")
                self.assertEqual(embed.fields[0].name, expected)

                await previous_page.callback(interaction)
                self.assertEqual(len(select.options), 25)
                self.assertTrue(previous_page.disabled)

    async def test_single_page_has_no_course_navigation_buttons(self):
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("DELETE FROM Courses WHERE courseID > 25")
            connection.commit()
        for class_name in ("filesView", "discussionsView"):
            with self.subTest(menu=class_name):
                view = self.bot[class_name]()
                select = next(
                    item for item in view.children if isinstance(item, Select)
                )
                self.assertEqual(len(select.options), 25)
                self.assertNotIn(
                    "Next courses",
                    [getattr(item, "label", None) for item in view.children],
                )
