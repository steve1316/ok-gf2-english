"""Tests for the Clear Event Story task.

Screen reading is checked on real captures, and the walking, stage and part logic on small fakes of the game. It is a module of its own because the
framework allows one task class per process. Run with `python -m unittest tests.TestGlobalStory -v` from the repo root.
"""

import importlib
import unittest
from unittest import mock

import numpy as np
from ok import Box
from ok.test.TaskTestCase import TaskTestCase
from ok.ui.qt.common.config import Language

from src.config import config

# `global` is a Python keyword, so `src/global/` is reached through importlib.
story = importlib.import_module('src.global.GlobalStoryTask')
daily = importlib.import_module('src.global.GlobalDailyTask')
stages = importlib.import_module('src.global.StageMap')
Task = story.GlobalStoryTask

# How far apart the fake map's columns sit, as the real stages do at 1920 wide.
PITCH = 460
# The label's left edge when its column is under the chevron.
SPOT_X = 638


class FakeMap:
    """A stage map that pulls an opened stage under the chevron and stops scrolling at both ends, as the game's does."""

    walk_tree = Task.walk_tree
    walk_to_start = Task.walk_to_start
    open_stage_in_view = Task.open_stage_in_view
    play = Task.play
    play_unplayed = Task.play_unplayed
    clear_from_spot = Task.clear_from_spot
    clear_supply = Task.clear_supply
    next_supply_stage = Task.next_supply_stage
    clear_side_stages = Task.clear_side_stages
    auto_is_live = Task.auto_is_live
    width, height = 1920, 1080

    def __init__(self, stages, start='KA-4', stuck=(), unmarked=(), unread=()):
        """Lay the stages out and put one under the chevron.

        Args:
            stages: Name to `(column, side row, state)`, where the state is `cleared`, `open` or `locked`.
            start: The stage the map opens on.
            stuck: Names whose panel never comes up.
            unmarked: Names that get no check mark when played.
            unread: Names whose label OCR never reads.
        """
        self.stages = {name: list(spec) for name, spec in stages.items()}
        self.stuck, self.unmarked, self.unread = stuck, unmarked, unread
        self.played, self.opened, self.short_stages = [], [], []
        self.stages_played, self.walked, self.showing, self.panel = 0, None, None, False
        self.box = mock.Mock()
        self.pull(start)

    def pull(self, name):
        """Scroll the map so a stage's column is under the chevron, as far as the ends allow.

        Args:
            name: The stage to pull across.
        """
        last = max(column for column, _, _ in self.stages.values())
        column = min(max(self.stages[name][0], 0), max(last - 2, 0))
        self.shift = SPOT_X - column * PITCH

    def pick(self, pc, android):
        return pc

    def is_adb(self):
        return False

    def stage_labels(self):
        boxes = [Box(column * PITCH + self.shift, 341 if side else 512, 104, 30, name=name) for name, (column, side, _) in self.stages.items()]
        return sorted((box for box in boxes if 58 < box.x < self.width and box.name not in self.unread), key=lambda box: box.x)

    def is_cleared(self, box):
        return self.stages[box.name][2] == 'cleared'

    def is_locked(self, box):
        return self.stages[box.name][2] == 'locked'

    def stage_on_spot(self):
        return next((box for box in self.stage_labels() if box.y == 512 and abs(box.x - SPOT_X) < 96), None)

    def click_relative(self, x, y, **kwargs):
        for name, (column, side, _) in self.stages.items():
            if not side and abs(column * PITCH + self.shift + 52 - x * self.width) < 96 and abs(527 - y * self.height) < 20:
                self.opened.append(name)
                self.showing, self.panel = name, True
                self.pull(name)
                return

    def open_panel(self, box, **kwargs):
        self.opened.append(box.name)
        if box.name in self.stuck:
            return False
        self.showing = box.name
        self.pull(box.name)
        return True

    def play_stage(self):
        name = self.showing
        self.played.append(name)
        if name not in self.unmarked:
            self.stages[name][2] = 'cleared'
            if waiting := sorted((spec[0], other) for other, spec in self.stages.items() if spec[2] == 'locked'):
                self.stages[waiting[0][1]][2] = 'open'
                self.pull(waiting[0][1])
        return stages.Played(False, name)

    def read_title(self, boxes=None):
        return self.showing

    def wait_ocr(self, match=None, **kwargs):
        return [True] if match is not story.STAGE_PANEL or self.panel else []

    def back(self):
        self.panel = False

    def find_boxes(self, *args, **kwargs):
        return []

    def ocr(self, **kwargs):
        return []

    def stars(self):
        return None

    def calculate_color_percentage(self, *args):
        return 0.0

    def log_info(self, *args, **kwargs):
        pass

    def sleep(self, *args):
        pass

    def tally(self, *args):
        pass


class LiveAutoMap(FakeMap):
    """A map whose first stage is cleared with a check mark the bot does not know, so only its panel's live `Auto` says so."""

    def find_boxes(self, *args, **kwargs):
        return [Box(1600, 1000, 80, 30, name='Auto')] if kwargs.get('match') is not None and self.showing == 'AF-1' else []

    def calculate_color_percentage(self, *args):
        return 0.7


class Screens:
    """Feeds `play_stage` a scripted run of screens and notes what it presses."""

    play_stage = Task.play_stage
    width, height = 1920, 1080

    def __init__(self, actions):
        """Script the screens.

        Args:
            actions: The `stage_action` result for each look, in order.
        """
        self.actions, self.clicks, self.backs = list(actions), [], 0
        self.frame = np.zeros((self.height, self.width, 3), np.uint8)

    def run(self):
        """Play through the script.

        Returns:
            What `play_stage` returned, or `still waiting` when it was still looking once the script ran out.
        """
        def scripted(boxes, width, height):
            if not self.actions:
                raise StopIteration
            action = self.actions.pop(0)
            return action, action

        with mock.patch.object(stages, 'stage_action', scripted):
            try:
                return self.play_stage()
            except StopIteration:
                return 'still waiting'

    def click(self, box, **kwargs):
        self.clicks.append(box)

    def click_relative(self, x, y, **kwargs):
        self.clicks.append('tap' if (x, y) == stages.TAP_SPOT else 'at')

    def find_boxes(self, *args, **kwargs):
        return 'confirm' if kwargs.get('match') is stages.CONFIRM else []

    def back(self):
        self.backs += 1

    def read_title(self, boxes):
        return 'Title'

    def next_frame(self):
        pass

    def ocr(self, **kwargs):
        return []

    def box_of_screen(self, *args):
        return None

    def sleep(self, seconds):
        pass

    def log_info(self, *args, **kwargs):
        pass


class Card:
    """Just enough of the task for `first_clear_supply`, on an event page with one finished and one unfinished part."""

    first_clear_supply = daily.GlobalDailyTask.first_clear_supply
    width = 1920

    def __init__(self, tickets):
        """Set up the event page.

        Args:
            tickets: The event ticket count at each read, or None when it cannot be read.
        """
        self.tickets, self.calls = list(tickets), []
        self.cards = [Box(x, y, w, 30, name=name) for x, y, w, name in ((300, 900, 90, 'Part 1'), (260, 980, 260, 'Story 100% Supply 100%'),
                                                                         (900, 900, 90, 'Part 1.5'), (860, 980, 260, 'Story 100% Supply 20%'))]

    def event_tickets(self):
        return self.tickets.pop(0)

    def read_part_band(self):
        return self.cards

    def click(self, box):
        self.calls.append(box.name)

    def press_supply_tab(self):
        return True

    def clear_supply(self, tickets):
        self.calls.append(f'supply {tickets}')
        return True

    def go_home(self):
        pass

    def open_event(self, slot):
        return True

    def log_info(self, *args, **kwargs):
        pass


def story_tree():
    """A main line cleared up to `KA-4`, with two open side stages.

    Returns:
        The stages, as `FakeMap` takes them.
    """
    main = {f'KA-{n}': (n, 0, 'cleared' if n < 4 else 'open' if n == 4 else 'locked') for n in range(1, 8)}
    return {**main, 'KZ-1': (2, 1, 'open'), 'KZ-2': (6, 1, 'open')}


def supply_map():
    """A Supply line with its first stage cleared.

    Returns:
        The stages, as `FakeMap` takes them.
    """
    return {f'AF-{n}': (n, 0, 'cleared' if n < 2 else 'open' if n == 2 else 'locked') for n in range(1, 6)}


class TestWalk(unittest.TestCase):
    """Which stages get played on a fake map."""

    def test_a_swiped_map_is_read_only_once_it_stops_gliding(self):
        # Reading straight after a drag put a tap 166 pixels past `AE-2-4`, which gave up on the part.
        reads = [[Box(x, 712, 112, 47, name='AE-2-4')] for x in (1395, 1300, 1229, 1229, 900)]
        screen = mock.Mock(width=1920, stage_labels=lambda: reads.pop(0))
        screen.unmoved = lambda before, after: Task.unmoved(screen, before, after)
        self.assertTrue(Task.swipe_tree(screen, 1, [Box(1800, 712, 112, 47, name='AE-2-4')]))
        self.assertEqual(1, len(reads), 'it stopped looking once two reads agreed, and not before')

    def test_the_main_line_then_the_side_stages_are_cleared(self):
        game = FakeMap(story_tree())
        self.assertTrue(game.clear_from_spot())
        # The fake stops scrolling two columns short of its end, so the last two stages are left for the walk.
        self.assertEqual(['KA-4', 'KA-5'], game.played)
        self.assertTrue(game.clear_side_stages())
        self.assertEqual(['KA-6', 'KA-7', 'KZ-1', 'KZ-2'], sorted(game.played[2:]))

    def test_a_swallowed_press_stops_the_part(self):
        game = FakeMap(story_tree(), stuck=('KA-4',))
        self.assertFalse(game.clear_from_spot())
        self.assertEqual([], game.played)

    def test_a_stage_that_gets_no_check_mark_is_not_played_twice(self):
        for name, run in (('KA-4', FakeMap.clear_from_spot), ('KZ-1', FakeMap.clear_side_stages)):
            game = FakeMap(story_tree(), unmarked=(name,))
            self.assertFalse(run(game), name)
            self.assertEqual(1, game.played.count(name))

    def test_an_unread_label_does_not_cut_the_walk_short(self):
        stages = story_tree()
        del stages['KZ-2']
        stages['KZ-1'] = (0, 1, 'open')
        game = FakeMap(stages, 'KA-7', unread=('KA-2', 'KA-3', 'KA-5', 'KA-6'))
        self.assertTrue(game.walk_to_start())
        self.assertIn('KA-1', game.opened)


class TestSupply(unittest.TestCase):
    """What gets spent on the Supply map."""

    def test_the_last_stages_are_reached_though_the_map_stops_scrolling(self):
        game = FakeMap(supply_map(), 'AF-2')
        self.assertTrue(game.clear_supply(6))
        self.assertEqual(['AF-2', 'AF-3', 'AF-4', 'AF-5'], game.played)

    def test_only_as_many_stages_as_tickets_are_played(self):
        for tickets, played in ((0, []), (1, ['AF-2'])):
            game = FakeMap(supply_map(), 'AF-2')
            self.assertTrue(game.clear_supply(tickets))
            self.assertEqual(played, game.played)

    def test_a_stage_with_a_live_auto_is_passed_over(self):
        """Giving up there left the rest of the map unplayed on 2026-12-31. The stage costs no ticket, so one still reaches the next."""
        game = LiveAutoMap({**supply_map(), 'AF-1': (1, 0, 'open')}, 'AF-1')
        self.assertTrue(game.clear_supply(1))
        self.assertEqual((['AF-1', 'AF-2'], ['AF-2']), (game.opened, game.played))


class TestPlayStage(unittest.TestCase):
    """What a run of screens gets pressed."""

    def test_nothing_is_tapped_before_the_stage_is_pressed(self):
        screens = Screens(['wait', 'press', 'wait'])
        screens.run()
        self.assertEqual(['press', 'tap'], screens.clicks)

    def test_a_reminder_is_only_confirmed_after_a_skip(self):
        unasked = Screens(['remind', 'map'])
        unasked.run()
        self.assertEqual([], unasked.clicks)
        skipped = Screens(['skip', 'remind', 'map', 'map'])
        self.assertEqual(stages.Played(False, ''), skipped.run())
        self.assertEqual(['skip', 'remind', 'confirm'], skipped.clicks)

    def test_a_popup_is_not_taken_as_the_stage_having_run(self):
        screens = Screens(['press', 'popup', 'press'])
        screens.run()
        self.assertEqual(0, screens.backs)


class TestFirstClear(unittest.TestCase):
    """Where event tickets go before the auto battles."""

    def test_only_an_unfinished_part_gets_tickets(self):
        for tickets, wanted in (([None], []), ([0], []), ([6, 1], ['Story 100% Supply 20%', 'supply 6'])):
            card = Card(tickets)
            self.assertTrue(card.first_clear_supply(1))
            self.assertEqual(wanted, card.calls, tickets)


class TestEventPage(unittest.TestCase):
    """What happens to an event slot that has nothing to work on."""

    def test_a_locked_part_is_reported_and_skipped(self):
        task = mock.Mock()
        task.read_parts.return_value = ([], [2.0])
        self.assertTrue(Task.clear_event(task, 1, {}))
        task.log_info.assert_called_once_with('Part 2 is not open yet.')
        task.clear_part.assert_not_called()


class TestFrames(TaskTestCase):
    """What is read off real captures."""

    task_class = Task
    lang = Language.ENGLISH
    config = config

    def test_every_kept_screen_gets_its_action(self):
        wanted = {'panel_view': 'press', 'panel_challenge': 'press', 'dialogue': 'skip', 'battle_dialogue': 'skip', 'deploy': 'combat',
                  'mission_completed': 'completed', 'results': 'confirm', 'items_obtained': 'popup', 'tree_side_open': 'map', 'loading': 'wait',
                  'panel_locked': 'wait', 'battle_hud': 'battle', 'mission_line': 'wait'}
        got = {}
        for name in wanted:
            self.set_image(f'tests/images/story_{name}.jpg')
            got[name] = stages.stage_action(self.task.ocr(), self.task.width, self.task.height)[0]
        self.assertEqual(wanted, got)
        # A locked panel has no button, and its message is what says it is up, on the half of the screen the walk reads.
        self.set_image('tests/images/story_panel_locked.jpg')
        self.assertTrue(self.task.find_boxes(self.task.ocr(box=self.task.box.right), match=stages.STAGE_PANEL))

    def test_the_map_is_known_when_art_spoils_its_title(self):
        # The whole-frame read of this Iliad Part 2 map gets `Sto` for its title, which left the stage loop tapping the sky.
        self.set_image('tests/images/story_tree_title_glitch.jpg')
        task, real, script = self.task, stages.stage_action, [('press', None), ('skip', None)]

        def action(boxes, width, height):
            return script.pop(0) if script else real(boxes, width, height)

        with mock.patch.object(stages, 'stage_action', action), mock.patch.object(stages, 'EVENT_BATTLE_TIME_OUT', 5), \
                mock.patch.multiple(task, click=mock.DEFAULT, click_relative=mock.DEFAULT, next_frame=mock.DEFAULT, sleep=mock.DEFAULT,
                                    read_title=mock.Mock(return_value='')):
            self.assertEqual(stages.Played(False, ''), task.play_stage())

    def test_a_skip_read_as_one_bar_is_clicked_on_its_skip_word(self):
        self.set_image('tests/images/story_dialogue_merged_skip.jpg')
        box = stages.stage_action(self.task.ocr(), self.task.width, self.task.height)[1]
        self.assertEqual('Skip', box.name)
        self.assertGreater(box.x, 0.79 * self.task.width)

    def test_the_close_x_is_found_only_on_the_tutorial_popup(self):
        for name, shown in (('tutorial_popup', True), ('mission_line', False), ('battle_hud', False), ('deploy', False), ('loading', False)):
            self.set_image(f'tests/images/story_{name}.jpg')
            self.assertEqual(shown, stages.close_cross(self.task.frame), name)

    def test_cleared_and_locked_stages_are_told_apart(self):
        self.set_image('tests/images/story_tree_side_open.jpg')
        states = [(self.task.is_cleared(label), self.task.is_locked(label)) for label in self.task.stage_labels()]
        cleared, unlocked, locked = (True, False), (False, False), (False, True)
        self.assertEqual([cleared, unlocked, unlocked, locked, locked, locked], states)
        self.assertEqual('KA-1-5', self.task.stage_on_spot().name)
        # As OCR once read a cleared stage's label: early and cut short, so the mark sat between the two places looked at.
        self.set_image('tests/images/story_tree_tick_cut.jpg')
        self.assertTrue(self.task.is_cleared(Box(614, 512, 108, 28, name='AA-1-')))
        # An event whose check mark is white. The first stage was taken for an uncleared one on 2026-12-31.
        self.set_image('tests/images/supply_map_white_check_android.jpg')
        with mock.patch.object(self.task, 'is_adb', return_value=True):
            self.assertEqual('CF-1-2', self.task.open_stage_in_view().name)

    def test_the_part_cards_are_read(self):
        for name, parts, locked in (('story_event_parts', [(1.0, 23, 100), (1.5, 1, 0)], [2.0]),
                                    ('event_parts_supply_100', [(1.0, 0, 100)], [1.5, 2.0])):
            self.set_image(f'tests/images/{name}.jpg')
            boxes = self.task.find_boxes(self.task.ocr(box=self.task.box.bottom), boundary=self.task.box_of_screen(*daily.PART_BAND))
            found, waiting = story.read_cards(boxes, self.task.width)
            self.assertEqual((parts, locked), ([(part.number, part.story, part.supply) for part in found], waiting), name)


if __name__ == '__main__':
    unittest.main()
