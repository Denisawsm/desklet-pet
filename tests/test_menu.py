"""Headless tests for the Pomodoro button-set selection in the quick menu (M6).

Only the static button-set helper is exercised, so no GTK widgets are
created and no display is required.
"""

import unittest

from desklet_pet.menu import QuickMenu
from desklet_pet.features.pomodoro import (
    PHASE_LONG_BREAK,
    PHASE_PAUSED,
    PHASE_SHORT_BREAK,
    PHASE_STOPPED,
    PHASE_WORK,
)


class TestPomoButtonSet(unittest.TestCase):
    """The Pomodoro action button set must match the engine phase."""

    def labels_for(self, phase: str) -> list[str]:
        return [spec[0] for spec in QuickMenu.pomo_button_specs(phase)]

    def test_stopped_phase(self):
        self.assertEqual(self.labels_for(PHASE_STOPPED), ["Start"])

    def test_work_phase(self):
        self.assertEqual(self.labels_for(PHASE_WORK), ["Pause", "Skip", "Reset"])

    def test_short_break_phase(self):
        self.assertEqual(
            self.labels_for(PHASE_SHORT_BREAK), ["Pause", "Skip", "Reset"]
        )

    def test_long_break_phase(self):
        self.assertEqual(
            self.labels_for(PHASE_LONG_BREAK), ["Pause", "Skip", "Reset"]
        )

    def test_paused_phase(self):
        self.assertEqual(self.labels_for(PHASE_PAUSED), ["Resume", "Skip", "Reset"])


if __name__ == "__main__":
    unittest.main()
