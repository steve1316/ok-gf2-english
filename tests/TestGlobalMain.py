import builtins
import dis
import importlib
import os
import re
import runpy
import tempfile
import time
import types
import unittest

import cv2
import numpy as np
import pywintypes

from unittest import mock

from ok import Box, find_boxes_by_name, relative_box
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QHeaderView, QTableWidget, QTableWidgetItem, QWidget
from ok.task.task import OCR, BaseTask, ExecutorOperation
from ok.ui.qt.common.config import Language
from ok.ui.qt.kit.dialogs import Dialog
from ok.ui.qt.kit.icons import load_icon
from ok.ui.qt.kit.theme import Theme, contrast_ratio, theme
from ok.util.color import calculate_color_percentage
from ok.test.TaskTestCase import TaskTestCase
from src.config import config

# src/global/ cannot be imported statically because `global` is a Python keyword, so the class is
# resolved the same way the framework resolves it - by name, through importlib.
GlobalDailyTask = importlib.import_module('src.global.GlobalDailyTask').GlobalDailyTask
BaseGlobalTask = importlib.import_module('src.global.BaseGlobalTask').BaseGlobalTask


def region_selected(region_name):
    """Patch region setup as if `region_name` were selected.

    Every hide and move goes through `_set_after_post_init`, so patching it keeps the real task classes unwrapped.

    Args:
        region_name: The Game Client value to pretend is saved, `Global` or `CN`.

    Returns:
        A context manager holding the patches.
    """
    return mock.patch.multiple(importlib.import_module('src.region'), current_region=lambda *_: region_name, _set_after_post_init=mock.DEFAULT)


class TestGlobalMain(TaskTestCase):
    task_class = GlobalDailyTask
    lang = Language.ENGLISH
    config = config

    def test_an_emulators_wishlist_badges_and_claim_all_are_read(self):
        """OCR reads neither the lone 1 nor the cut off badge, and loses the space in Claim All. Each of them cost a run on 2027-01-01."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/wishlist_rail_android.jpg')
        self.assertEqual(['Battlelog', 'Growth'], [pattern.pattern for pattern in self.task.flagged_on_screen()])
        self.set_image('tests/images/crystal_collection_claim_all.jpg')
        self.assertTrue(self.task.ocr(match=daily.CLAIM_ALL, box=self.task.box.bottom_right))

    def test_a_press_that_took_covers_both_water_bands_on_real_frames(self):
        """Captured around one live press. The counter band read blank on these, which is what raised the false warning."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for name in ('water_watering_animation', 'water_items_obtained'):
            self.set_image(f'tests/images/{name}.jpg')
            self.assertFalse(self.task.ocr(box=self.task.box_of_screen(*daily.WATER_BUTTON_BAND), match=daily.WATER), f'{name} should hide the Water button')
            self.assertEqual([], self.task.ocr(box=self.task.box_of_screen(*daily.WATER_COUNTER_BAND)), f'{name} should hide the counter')

    def test_real_ocr_and_the_real_colour_helper_tell_the_tabs_apart(self):
        """The fakes stub both of these, so this is the one place the label OCR really finds and the framework's reading meet."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        tabs = {tab.pattern: tab for tab in daily.FREE_BOX_TABS}
        for strip, badged in (('shop_tabs_regular_badged', True), ('shop_tabs_no_badge', False)):
            frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            image = cv2.imread(f'tests/images/{strip}.png')
            frame[:image.shape[0]] = image
            with tempfile.TemporaryDirectory() as folder:
                full = os.path.join(folder, 'full.png')
                cv2.imwrite(full, frame)
                self.set_image(full)
                for pattern, tab in tabs.items():
                    found = self.task.ocr(box=self.task.box.top, match=tab)
                    self.assertTrue(found, f'{pattern} on {strip}')
                    expected = badged and tab.search('Regular') is not None
                    self.assertEqual(expected, self.task.tab_has_badge(found[0], tab), f'{pattern} on {strip}')

    def test_is_main_on_english_home_screen(self):
        """The Global home screen should be recognised from its English labels plus the two home-only icons."""
        self.set_image('tests/images/english_main.png')
        self.assertTrue(self.task.is_main())

        self.set_image('tests/images/english_main2.png')
        self.assertTrue(self.task.is_main())

    def test_ocr_text_is_not_translated_to_chinese(self):
        """Global tasks must see English.

        `Recruitment` has an entry in `i18n/en_US/LC_MESSAGES/ocr.po` mapping it onto the Chinese literal the CN tasks expect. A Global task overrides
        `fix_texts`, so it should read the English straight off the screen instead.
        """
        self.set_image('tests/images/english_main.png')
        boxes = self.task.ocr(box='right')
        names = [b.name for b in boxes]
        self.assertTrue(any(re.search('Recruitment', n, re.I) for n in names), f'expected English text, got {names}')
        self.assertFalse(any('招募' in n for n in names), f'text was translated into Chinese: {names}')

    def test_the_loop_summary_is_seen_when_its_title_is_split(self):
        """An emulator run waited out all 20 minutes on this screen because OCR read the title as "Loop" and "ended"."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/android_loop_ended.jpg')
        self.assertTrue(self.task.ocr(box=self.task.box.top, match=daily.LOOP_ENDED))

    def test_the_last_stage_on_a_real_supply_map_is_the_one_picked(self):
        """Iliad Part 1's Supply map, captured by the flow check that ran KF-1-4 because KF-1-5 never read whole live."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/event_supply_map.jpg')
        stage = daily.rightmost_stage(self.task.ocr(box=self.task.box_of_screen(*daily.STAGE_BAND)))
        self.assertIsNotNone(stage)
        self.assertGreater(stage.x, 1200, f'expected KF-1-5, the rightmost stage, got {stage.name!r} at {stage.x}')

    def test_the_third_banner_is_clicked_where_a_scrolled_list_puts_it(self):
        """The list sat 48 pixels up and the fixed spot for slot 3 fell in the gap under Iliad."""
        self.set_image('tests/images/home_banners_scrolled.jpg')
        clicks = []
        with mock.patch.object(self.task, 'click_relative', lambda x, y: clicks.append(y * self.task.height)), \
                mock.patch.object(self.task, 'wait_page', return_value=True):
            self.task.open_event(3)
        self.assertAlmostEqual(292, clicks[0], delta=8)

    def test_a_locked_part_card_is_not_taken_for_the_supply_button(self):
        """Iliad's locked Part 1.5 card reads "Story 0% Supply 0%" right where older events kept a bare Supply button.

        The first two frames are the Iliad page with only Part 1 open. The release run pressed the locked card three times and gave up. On the emulator
        frame OCR read Part 1.5's link as "Supply" apart from its "100%", and the run took that for the older layout's button and never opened the card.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/event_parts_supply_100.jpg')
        entry, on_card = self.task.supply_entry()
        self.assertLess(entry.x, self.task.width / 2, f'should open Part 1, got {entry.name!r} at {entry.x}')
        self.assertTrue(on_card, f'should open a card, not press {entry.name!r} as the Supply button')
        # Part 1 has nothing cleared here, so there is nothing to open at all, and least of all the locked card.
        self.set_image('tests/images/event_parts_locked_part_right.jpg')
        self.assertIsNone(self.task.supply_entry())
        self.set_image('tests/images/android_event_parts_split_supply.png')
        entry, on_card = self.task.supply_entry()
        self.assertGreater(entry.x, self.task.width / 2, f'should open Part 1.5, got {entry.name!r} at {entry.x}')
        self.assertTrue(on_card, f'should open a card, not press {entry.name!r} as the Supply button')
        # Part 1.5 is finished, which its split "100%" still has to say, or the first clear walks its map again for nothing.
        cards = self.task.read_part_band()
        self.assertEqual([], daily.uncleared_supply_links(cards, self.task.width))

    def press(self, method, found, **kwargs):
        """Run one press with the reads and the input stubbed out.

        Args:
            method: The press method under test.
            found: What the stubbed read returns.
            **kwargs: Passed to `method`.

        Returns:
            A (done, looked) pair - what it did in order, as ('sleep', seconds) and ('press',) entries, and the mock standing in for the read.
        """
        done = []
        with (
            mock.patch.object(OCR, 'wait_ocr', return_value=found) as looked,
            mock.patch.object(ExecutorOperation, 'sleep', side_effect=lambda seconds: done.append(('sleep', seconds))),
            mock.patch.object(ExecutorOperation, 'click_box', side_effect=lambda *a, **k: done.append(('press',))),
            mock.patch.object(BaseGlobalTask, 'click_box_by_match_position', side_effect=lambda *a, **k: done.append(('press',))),
        ):
            method(**kwargs)
        return done, looked

    def test_a_button_is_not_pressed_the_moment_it_appears(self):
        """A button drawn while its page is still animating in is not live, and a press sent then is accepted by nothing.

        The pause is a plain wait: `settle_time` starts over on any pass that misses the text, and this game's OCR drops a word often enough that a button on
        screen never settles. Asking for it turned Claim All into a five-second timeout on a screen that had been showing it the whole time.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        found = [Box(1694, 1007, 190, 60, name='Claim All')]
        done, looked = self.press(self.task.wait_click_ocr, found, match=re.compile('Claim All'))
        self.assertEqual([('sleep', base.BUTTON_PAUSE), ('press',)], done, 'the pause has to come between finding the button and pressing it')
        self.assertNotIn('settle_time', looked.call_args.kwargs)

    def topics_on(self, name):
        """Read Tea Time's talk topics off a kept frame, the way `pick_new_topic` does.

        Args:
            name: The fixture's filename under `tests/images/`, without the extension.

        Returns:
            Each topic's OCR box, by name.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image(f'tests/images/{name}.png')
        return {topic.name: topic for topic in self.task.ocr(match=daily.TOPIC, box=self.task.box_of_screen(*daily.TOPIC_BAND))}

    def picked_on(self, name):
        """The names of the topics on a kept frame that carry the check.

        Args:
            name: The fixture's filename under `tests/images/`, without the extension.

        Returns:
            The set of topic names that read as picked before.
        """
        return {label for label, topic in self.topics_on(name).items() if self.task.topic_is_picked(topic, self.task.frame)}

    def test_every_tea_time_topic_is_read(self):
        """The picked one is drawn in faded text, and it still has to be read to be told apart rather than missed."""
        names = {'About Pets', 'About Leadership', 'About Perfectionism', 'About Bikes', 'About Exclusivity'}
        self.assertEqual(names, set(self.topics_on('tea_time_topics_none_picked')))
        self.assertEqual(names, set(self.topics_on('tea_time_topics_one_picked')))

    def test_only_the_checked_topic_reads_as_picked(self):
        """The same scene before and after About Leadership was picked. Nothing else on either frame carries any green-dominant pixel at all."""
        self.assertEqual(set(), self.picked_on('tea_time_topics_none_picked'))
        self.assertEqual({'About Leadership'}, self.picked_on('tea_time_topics_one_picked'))

    def built_tasks(self):
        """Every registered task as the framework built it, keyed by class name.

        Returns:
            A dict of class name to task instance, from the live executor this harness set up.
        """
        from ok import og

        return {type(task).__name__: task for task in og.executor.onetime_tasks}

    def test_task_positions_did_not_move(self):
        """Shortcuts and scheduled tasks run a task by its `-t N` position, so grouping and hiding must leave the order alone."""
        names = list(self.built_tasks())
        self.assertEqual(['DiagnosisTask', 'GlobalDailyTask', 'GlobalWeeklyTask', 'RunGoHome', 'RunStartLoop', 'RunShop', 'RunEventSupply',
                          'RunBoundaryPush', 'RunPeakValue', 'RunCrewDeck', 'RunWishlist', 'RunBossFight', 'GlobalStoryTask'], names[names.index('DiagnosisTask'):])

    def test_every_shipped_icon_is_used_and_loads_as_plain_paths(self):
        """Qt's SVG Tiny renderer drops CSS, filters and text without complaint, so they would only show up as a blank row."""
        task_icons = importlib.import_module('src.task_icons')
        shipped = sorted(task_icons.ICON_DIR.glob('*.svg'))
        self.assertEqual(15, len(shipped))
        for path in shipped:
            with self.subTest(path.name):
                markup = path.read_text(encoding='ascii')
                self.assertFalse(load_icon(str(path)).isNull())
                self.assertEqual(set(), set(re.findall(r'<(\w+)', markup)) - {'svg', 'path'})
                self.assertIn(task_icons.KEY_PLACEHOLDER, markup)
                self.assertIn(task_icons.INK_PLACEHOLDER, markup)

    def test_links_are_readable_on_the_dialog_they_are_shown_in(self):
        """With no Link colour the palette kept Windows' own, a dark shade of the accent that read at 1.4:1 on the dark theme."""
        self.addCleanup(theme.set_accent, theme.accent())
        self.addCleanup(theme.set_theme, theme.mode)
        # Shown, because a label only takes its link colour from the app's palette once the window it is added to is on screen.
        parent = QWidget()
        parent.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        theme.install(parent)
        parent.show()
        self.addCleanup(parent.deleteLater)
        for accent in ('#E81123', '#0078D4'):
            for mode in (Theme.DARK, Theme.LIGHT):
                with self.subTest(accent=accent, mode=mode):
                    theme.set_accent(accent)
                    theme.set_theme(mode)
                    dialog = Dialog(parent, 'Instructions')
                    self.addCleanup(dialog.deleteLater)
                    link = dialog.message_label.palette().color(QPalette.ColorRole.Link)
                    self.assertGreaterEqual(contrast_ratio(link, theme.color('surface')), 4.5, link.name())


class TestMenuLabelFilter(unittest.TestCase):
    """Guards the home-screen check against text that merely mentions the menu entries.

    Every string here came out of a real run's OCR, not from imagination.
    """

    def test_loading_screen_prose_is_rejected(self):
        """A loading screen describing the ship once satisfied the home check and stopped the bot early."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        for name in ('gine Room, Refitting Room,', 'a Crew Deck, Lounge and other', 'Do you wish to leave the Crew Deck?'):
            self.assertFalse(base.is_menu_label(name), f'{name!r} is prose, not a menu entry')


class TestPurchaseSafety(unittest.TestCase):
    """Guards the one flow that could spend real money.

    Coordinates are measured off a real screenshot of the Daily Supply Box dialog at 1920x1080, with the shop page visible around it.
    """

    def dialog_band(self):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        x, y, to_x, to_y = daily.DIALOG_BAND
        return x * 1920, y * 1080, to_x * 1920, to_y * 1080

    def test_band_covers_the_dialog_but_not_the_page_behind_it(self):
        """Reading the page behind the dialog once made it refuse a free box as costing $9.99."""
        x0, y0, x1, y1 = self.dialog_band()

        def inside(px, py):
            return x0 <= px <= x1 and y0 <= py <= y1

        for name, px, py in (('Free label', 1524, 297), ('dialog Purchase', 1213, 834), ('dialog Cancel', 745, 834)):
            self.assertTrue(inside(px, py), f'{name} belongs to the dialog and must be read')
        for name, px, py in (('background price', 817, 970), ('background Purchase', 875, 1020), ('currency total', 1810, 47)):
            self.assertFalse(inside(px, py), f'{name} is the page behind the dialog and must not be read')

    def test_the_card_grid_covers_every_page_a_free_box_appears_on(self):
        """Reading only the bottom-right corner claimed nothing at all on any page but Premium Selections.

        Positions are read off real 1920x1080 screenshots of the three pages a free box turns up on. The corner that used to be searched holds the box on
        the landing page only, so the two Quality Selection tabs went unclaimed without anything being reported.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        x, y, to_x, to_y = daily.CARD_GRID
        x0, y0, x1, y1 = x * 1920, y * 1080, to_x * 1920, to_y * 1080

        def inside(px, py):
            return x0 <= px <= x1 and y0 <= py <= y1

        for name, px, py in (('Treasured tab Weekly Joy Supply Box', 461, 848),
                             ('Regular tab Daily Supply Box', 461, 493),
                             ('Premium Selections Daily Supply Box', 1556, 1026)):
            self.assertTrue(inside(px, py), f'{name} is a claimable free box and must be read')
        for name, px, py in (('Quality Selection category', 141, 385), ('Treasured Gift Pack tab', 723, 144)):
            self.assertFalse(inside(px, py), f'{name} is navigation, not a box, and clicking it is not claiming')

    def test_cancel_and_purchase_never_match_each_other(self):
        """Closing the popup once it has switched to its paid tab must not be able to buy that pack.

        The two buttons sit side by side in the same dialog, so a pattern that matched both would turn the safety into a purchase.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertIsNone(base.CANCEL.search('Purchase'), 'CANCEL matches the Purchase button')
        self.assertIsNone(daily.PURCHASE.search('Cancel'), 'PURCHASE matches the Cancel button')
        self.assertIsNotNone(base.CANCEL.search('Cancel'))
        self.assertIsNotNone(daily.PURCHASE.search('Purchase'))

    def test_price_pattern_matches_money_and_not_dialog_prose(self):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for money in ('$ 9.99', '$0.99', '0.99', '11.99'):
            self.assertTrue(daily.PRICE.search(money), f'{money!r} must block a purchase')
        # Then three live reads of a blurred line at the foot of the free dialog - the dotted one refused the weekly box on 2026-10-19 - and the
        # same line with its dot landing two digits from the end.
        for prose in ('Current progress: 12/21', 'Daily Limit 1/1', '3 Hours', 'Free', 'Daily Supply Box',
                      '001002820.5589', '0010828205589', '0010100828205589', '00100282.05'):
            self.assertFalse(daily.PRICE.search(prose), f'{prose!r} appears in the free dialog and must not block it')


class TestWalkTimes(unittest.TestCase):
    """The Crew Deck is walked to on a timer, so the timings are the one part worth checking without a game."""

    def walk_times(self, option, key_count):
        return importlib.import_module('src.global.GlobalDailyTask').walk_times(option, key_count)

    def test_one_duration_per_movement_key(self):
        self.assertEqual([0.636, 1.25, 0.495], self.walk_times('0.636-1.25-0.495', 3))


class TestReverseWalk(unittest.TestCase):
    """Stations are chained inside one visit now, so the character walks back to the entrance rather than leaving and coming in again.

    Every walk is timed from the entrance, so the way back is the way out played backwards - the keys in the opposite order, each swapped for the one that
    undoes it, and the durations reversed to match.
    """

    def reverse_walk(self, keys, times):
        return importlib.import_module('src.global.GlobalDailyTask').reverse_walk(keys, times)

    def test_reversing_twice_gives_back_the_original_walk(self):
        """The property that makes chaining safe - a walk out and its walk back cancel exactly."""
        keys, times = ['d', 's', 'd'], [0.948, 1.035, 3.083]
        self.assertEqual((keys, times), self.reverse_walk(*self.reverse_walk(keys, times)))


class _OnPC:
    """The emulator checks a stand-in needs, answered as the PC client."""

    pick = BaseGlobalTask.pick

    def is_adb(self):
        return False

    def check_display(self):
        pass


class _CardScreen:
    """A stand-in for a task, showing `click_card_button` a fixed screen and recording what it clicks.

    The real `TaskTestCase` harness is a process-wide singleton, so a second one in this module tears down the first. Nothing here needs a live executor -
    the method under test only reads OCR boxes and clicks one - so it borrows the real method and the real box matcher and skips the harness entirely.
    """

    click_card_button = BaseGlobalTask.click_card_button

    def __init__(self, boxes):
        self.boxes = boxes
        self.clicked = []

    def ocr(self, *args, **kwargs):
        return self.boxes

    def find_boxes(self, boxes, match=None, boundary=None):
        return find_boxes_by_name(boxes, match) if match else boxes

    def click(self, box, **kwargs):
        self.clicked.append(box)


class TestCardButtonSelection(unittest.TestCase):
    """Guards the rule that picks one card's button out of a list where every card carries the same one.

    Coordinates are read off a real Boundary Push screenshot at 1920x1080. Breakthrough and Phase Clash are stacked and both show a `Proceed`, so clicking
    whichever OCR returned first is a coin flip between the mode we want and one we do not.
    """

    def cards(self):
        return [Box(415, 160, 250, 50, name='Breakthrough'),
                Box(1600, 360, 250, 50, name='Proceed'),
                Box(415, 510, 250, 50, name='Phase Clash'),
                Box(1600, 710, 250, 50, name='Proceed')]

    def test_picks_the_second_card_when_asked_for_it(self):
        """The rule has to be positional, not merely "the first Proceed on screen"."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        screen = _CardScreen(self.cards())
        screen.click_card_button(re.compile('Phase Clash', re.I), daily.PROCEED)
        self.assertEqual([710], [box.y for box in screen.clicked])

    def test_a_missing_card_clicks_nothing(self):
        """Clicking blind on a screen we did not expect is how a bot ends up in the wrong mode."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        screen = _CardScreen([Box(1600, 360, 250, 50, name='Proceed')])
        self.assertIsNone(screen.click_card_button(daily.BREAKTHROUGH, daily.PROCEED))
        self.assertEqual([], screen.clicked)


class _Activity(_OnPC):
    """A stand-in for the daily task, scripted with when the scene appears rather than with what each look returns.

    Borrows the real `finish_activity` and `skip_scene` for the same reason `_CardScreen` borrows its method - the harness is a process-wide singleton and
    nothing here needs a live executor. The looks are answered off a virtual clock so that a wait with a long budget can outlast the transition while the
    clearing loop's short looks cannot, which is the whole difference being tested.
    """

    finish_activity = GlobalDailyTask.finish_activity
    skip_scene = GlobalDailyTask.skip_scene
    confirm_summary = GlobalDailyTask.confirm_summary
    in_walkable_deck = GlobalDailyTask.in_walkable_deck

    def __init__(self, scene_at, presses_to_clear=1, summary_swallows=0, deck_back_at=None):
        self.scene_at = scene_at
        self.presses_left = presses_to_clear
        self.summary_swallows = summary_swallows
        self.summary_up = True
        # When the walkable deck comes back. None means it never does, which is what the older scripts
        # assume - they were written before the deck was what ended the loop.
        self.deck_back_at = deck_back_at
        self.now = 0.0
        self.skips = 0
        self.confirms = 0
        self.deck_looks = 0
        self.logged = []
        self.box = types.SimpleNamespace(top_right=None, bottom=None, top=None)

    def ocr(self, box=None, **kwargs):
        self.deck_looks += 1
        if self.deck_back_at is None or self.now < self.deck_back_at:
            return []
        daily = importlib.import_module('src.global.GlobalDailyTask')
        return [Box(30 + 100 * i, 83, 40, 30, name=key) for i, key in enumerate(daily.DECK_KEY_HINTS)]

    def find_boxes(self, boxes, match=None, boundary=None):
        return find_boxes_by_name(boxes, match) if match else boxes

    def scene_is_up(self):
        return self.scene_at <= self.now and self.presses_left > 0

    def spend(self, time_out):
        """Run the clock forward the way a look that found nothing does."""
        self.now += time_out

    def wait_ocr(self, match=None, box=None, time_out=0, **kwargs):
        if self.scene_at <= self.now + time_out and self.presses_left > 0:
            self.now = max(self.now, self.scene_at)
            return [Box(1770, 19, 104, 49, name='I Skip')]
        self.spend(time_out)
        return []

    def wait_click_ocr(self, match=None, box=None, time_out=0, **kwargs):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        if match is daily.SKIP:
            if not self.scene_is_up():
                self.spend(time_out)
                return None
            self.presses_left -= 1
            self.skips += 1
            self.spend(time_out)
            return Box(1770, 19, 104, 49, name='I Skip')
        if match is daily.CONFIRM and self.summary_up and not self.scene_is_up():
            self.confirms += 1
            self.spend(time_out)
            # A press that the button swallows is still a press, but the summary stays up behind it.
            if self.summary_swallows > 0:
                self.summary_swallows -= 1
            else:
                self.summary_up = False
            return Box(960, 900, 200, 60, name='Confirm')
        self.spend(time_out)
        return None

    def wait_pop_up(self, **kwargs):
        return None

    def dump_screen(self, name):
        pass

    def log_info(self, message, notify=False):
        self.logged.append(message)


class TestActivityStart(unittest.TestCase):
    """An activity is committed before its scene appears, and the clearing loop used to read that gap as the activity being over.

    A Tea Time run gave up about five seconds after Make was confirmed, then spent 26 seconds pressing Escape at a scene that ignores it. The dump taken on
    the way out listed the scene's own `I Skip` button, so it was on screen the whole time - nothing was looking for it any more.
    """

    def test_it_waits_out_the_transition_before_the_scene(self):
        """Six seconds outlasts the clearing loop's own looks, so only the start wait can bridge it."""
        screen = _Activity(scene_at=6)
        screen.finish_activity('Tea Time')
        self.assertEqual(1, screen.skips, 'gave up during the transition and never skipped the scene')

    def test_a_swallowed_confirm_is_pressed_again_within_the_pass(self):
        """The button animates in, so the first press can land on nothing and leave the summary up.

        Driven straight at `confirm_summary`, because the loop around it would eventually press again on its own - the point of pressing inside one pass is
        that the recovery does not cost a whole extra pass first.
        """
        screen = _Activity(scene_at=999, summary_swallows=1)
        self.assertEqual(2, screen.confirm_summary('Tea Time'), 'a swallowed press left the summary up and was never retried')
        self.assertFalse(screen.summary_up, 'the summary should be gone once the presser returns')

    def test_a_confirm_that_takes_is_not_pressed_again(self):
        """Pressing a second time into empty space is how the dish screen starts a battle instead of finishing."""
        screen = _Activity(scene_at=999)
        self.assertEqual(1, screen.confirm_summary('Tea Time'))

    def test_the_deck_coming_back_ends_the_loop_at_once(self):
        """The walkable deck is positive proof the activity is over.

        Every other ending has to be established by failing to find a button, and each of those failures costs its whole timeout - four of them in a row on
        a screen that had already gone back to the deck is what made the end of an activity take nine seconds.
        """
        screen = _Activity(scene_at=0, deck_back_at=0)
        screen.finish_activity('Delicious Cuisine')
        self.assertEqual(0, screen.skips, 'nothing should have been waited for once the deck was up')
        self.assertEqual(0, screen.confirms)
        self.assertTrue(any('back in the Crew Deck' in message for message in screen.logged))


class _TopicScene(_Activity):
    """The Tea Time scene, offering its talk topics from a given look on and on every look after - the worst case for picking more than one."""

    def __init__(self, offered_from=0):
        super().__init__(scene_at=0, presses_to_clear=2)
        # How many looks miss the bubbles first. More than none is a scene that opens on dialogue before its choice.
        self.offered_from = offered_from
        # Each look's `first` argument, in order.
        self.topic_looks = []

    def pick_new_topic(self, label, first=True):
        self.topic_looks.append(first)
        return len(self.topic_looks) > self.offered_from


class TestTeaTimeTopics(unittest.TestCase):
    """Tea Time's scene offers talk topics, and one never picked before is taken instead of skipping past the choice."""

    def test_the_choice_is_looked_at_once_then_the_scene_is_skipped(self):
        """Once across every pass of the clearing loop, not once per pass - the bubbles can linger after the click."""
        screen = _TopicScene()
        screen.finish_activity('Tea Time', topics=True)
        self.assertEqual([True], screen.topic_looks)
        self.assertEqual(2, screen.skips, 'the rest of the scene still has to be skipped')


class _Collection:
    """A stand-in for the daily task, scripted with how many presses the season-start animation eats.

    Borrows the real methods for the same reason `_CardScreen` does. Arrival is modelled as a flag the press flips only once it is no longer being
    swallowed, which is what the retry has to notice.
    """
    open_crystal_collection = GlobalDailyTask.open_crystal_collection
    dispatch_crystals = GlobalDailyTask.dispatch_crystals
    press_until = BaseGlobalTask.press_until
    wait_page = BaseGlobalTask.wait_page

    def __init__(self, animating_presses=0, has_dispatch=False, button_present=True):
        self.animating_presses = animating_presses
        self.has_dispatch = has_dispatch
        self.button_present = button_present
        self.arrived = False
        self.presses = 0
        self.dispatches = 0
        self.logged = []
        self.box = types.SimpleNamespace(bottom_right=None)

    def wait_click_ocr(self, match=None, box=None, time_out=0, **kwargs):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        if match is daily.CRYSTAL_COLLECTION:
            if self.arrived or not self.button_present:
                return None
            self.presses += 1
            # A press landing during the season-start animation is accepted by nothing.
            if self.animating_presses > 0:
                self.animating_presses -= 1
            else:
                self.arrived = True
            return Box(1344, 991, 190, 60, name='Crystal Collection')
        if match is daily.DISPATCH and self.has_dispatch:
            self.dispatches += 1
            return Box(1341, 1007, 220, 60, name='One-Click Dispatch')
        return None

    def wait_ocr(self, match=None, box=None, time_out=0, **kwargs):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        if match is daily.CLAIM_ALL and self.arrived:
            return [Box(1694, 1007, 190, 60, name='Claim All')]
        return []

    def wait_pop_up(self, **kwargs):
        return None

    def sleep(self, seconds):
        pass

    def log_info(self, message, notify=False):
        self.logged.append(message)


class TestCrystalCollection(unittest.TestCase):
    """At the start of a season the Breakthrough card animates for a few seconds with the Crystal Collection button drawn but not yet live.

    A press during that is accepted by nothing and the screen does not change, so the flow used to wait out a Claim All that was never coming and go home
    having collected nothing, without saying so.
    """

    def test_a_press_eaten_by_the_animation_is_repeated(self):
        screen = _Collection(animating_presses=1)
        self.assertTrue(screen.open_crystal_collection())
        self.assertEqual(2, screen.presses, 'the swallowed press was never followed by another')

    def test_it_gives_up_rather_than_pressing_forever(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        screen = _Collection(animating_presses=99)
        self.assertFalse(screen.open_crystal_collection())
        self.assertEqual(base.PRESS_ATTEMPTS, screen.presses)


class TestActiveDishes(unittest.TestCase):
    """The dish buff does not stack, so cooking while one is in effect spends ingredients for nothing.

    The line is read off the bottom of the dish screen, which is also covered in ingredient counters that must not be mistaken for it.
    """

    def parse(self, text):
        return importlib.import_module('src.global.GlobalDailyTask').parse_active_dishes(text)

    def test_ingredient_counters_are_not_mistaken_for_it(self):
        """The tiles read "1/20", "0/17" and so on. Matching one of those would skip cooking every run."""
        self.assertIsNone(self.parse('Rarity 1/20 1/17 0/12 0/14 Next'))


class TestActivityButtons(unittest.TestCase):
    """The Crew Deck activities end on screens where the wrong button is costly.

    The dish's closing screen puts `To Battle!` beside `Confirm`, the drink's confirmation puts `Cancel` beside it, and the flower's interaction list puts
    `Make Into Hairflower` directly below `Manage Flower`. Every pattern the flow clicks has to miss the neighbour.
    """

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def clickable_patterns(self):
        """Every pattern `crew_deck` clicks by name, so a new one cannot quietly opt out of this check."""
        daily = self.daily()
        base = importlib.import_module('src.global.BaseGlobalTask')
        return {
            'MAKE': daily.MAKE, 'NEXT': daily.NEXT, 'INVITE': daily.INVITE, 'MANAGE_FLOWER': daily.MANAGE_FLOWER, 'WATER': daily.WATER,
            'CONFIRM': base.CONFIRM, 'SKIP': base.SKIP, 'CLAIM_ALL': base.CLAIM_ALL,
        }

    def test_nothing_the_flow_clicks_matches_to_battle(self):
        """Starting a battle nobody asked for is the worst thing this flow could do."""
        label = 'To Battle!'
        self.assertIsNotNone(self.daily().TO_BATTLE.search(label), 'TO_BATTLE should describe the button it is named for')
        for name, pattern in self.clickable_patterns().items():
            self.assertIsNone(pattern.search(label), f'{name} matches the To Battle button on the dish summary')

    def test_nothing_the_flow_clicks_matches_make_into_hairflower(self):
        """Hairflower sits one line below Manage Flower and harvests the flower, throwing away every day of growth at once."""
        for name, pattern in self.clickable_patterns().items():
            self.assertIsNone(pattern.search('Make Into Hairflower'), f'{name} matches the Hairflower entry, which throws the grow away')


class TestEventTickets(unittest.TestCase):
    """Without tickets an event stage cannot be run, so the whole trip through the map and the auto dialog is wasted.

    The count has no label and shares its corner with an icon, so it is read by position out of whatever OCR returns there.
    """

    def parse(self, names):
        return importlib.import_module('src.global.GlobalDailyTask').parse_tickets(names)

    def test_an_empty_count_stops_the_flow(self):
        self.assertEqual(0, self.parse(['0']))

    def test_nothing_readable_is_unknown_rather_than_empty(self):
        """Returning 0 here would skip the event every run, and silently."""
        self.assertIsNone(self.parse([]))


class TestBannerSlots(unittest.TestCase):
    """Which of the home screen banners holds the event is not fixed, and two events can run at once.

    The setting is free text, so it is parsed where it is used rather than on entry - this repo has no config-entry validator.
    """

    def slots(self, option):
        return importlib.import_module('src.global.GlobalDailyTask').parse_banner_slots(option)

    def test_two_slots_run_in_the_order_written(self):
        self.assertEqual([1, 2], self.slots('1,2'))
        self.assertEqual([2, 3], self.slots('2,3'))

    def test_settings_that_name_no_usable_slot_are_rejected(self):
        """The flow catches this and says so. Falling back on slot 1 would quietly spend another event's Expenditure."""
        for option in ('', '   ', 'a', '0', '5', '1,', '1;2', '1.5'):
            with self.subTest(option=option):
                with self.assertRaises(ValueError):
                    self.slots(option)


class TestSuppliesLink(unittest.TestCase):
    """Newer events have no Supply button of their own - each part carries its own Supplies link, and the parts that have not opened yet must be left alone.

    Modelled on the Chiral Redundancy page at 1920 wide: Part 1's card along the bottom left, Part 2's along the bottom right.
    """

    WIDTH = 1920
    LEFT_CARD = 300
    RIGHT_CARD = 1580

    def pick(self, boxes):
        return importlib.import_module('src.global.GlobalDailyTask').pick_supplies_link(boxes, self.WIDTH)

    def text(self, x, name):
        """One thing OCR read on the part cards. Only the x matters - a card's own text is picked out by how close it sits."""
        return Box(x, 900, 200, 30, name=name)

    def card(self, x, number=None, locked=False):
        """The text one part card puts on screen, in the order OCR returns it.

        Args:
            x: Where the card's title starts.
            number: The part number in the title, or None for an event that does not split its title into parts.
            locked: Whether the card carries the "Not enabled" notice a part that has not opened yet shows.

        Returns:
            A list of `Box`.
        """
        title = f'Chiral Redundancy - Part {number}' if number else 'Chiral Redundancy'
        boxes = [self.text(x, title), self.text(x, 'Supplies 40%')]
        if locked:
            boxes.insert(0, self.text(x, 'Not enabled'))
        return boxes

    def iliad(self, *open_parts):
        """The Iliad page as OCR read it on the release run: Part 1 along the bottom left, Parts 1.5 and 2 stacked up the right.

        Args:
            open_parts: The parts ('1', '1.5', '2') whose cards have opened. The rest carry their "Not enabled" notice.

        Returns:
            A list of `Box`.
        """
        cards = {
            '1': (Box(112, 967, 148, 28, name='Iliad -Part 1'), Box(112, 999, 216, 31, name='Story 0% Supply 40%')),
            '1.5': (Box(1705, 820, 132, 38, name='Not enabled'), Box(1666, 862, 170, 27, name='lliad - Part 1.5'), Box(1620, 891, 216, 34, name='Story 0% Supply 40%')),
            '2': (Box(1687, 939, 142, 40, name='Not enabled'), Box(1670, 979, 148, 28, name='Iliad-Part2'), Box(1717, 1002, 98, 41, name='Story0%')),
        }
        return [box for part, card in cards.items() for box in card if part not in open_parts or box.name != 'Not enabled']

    def test_a_card_reading_supply_instead_of_supplies_still_opens(self):
        """Iliad words its cards "Supply" where Chiral Redundancy said "Supplies"."""
        self.assertEqual(112, self.pick(self.iliad('1')).x)

    def test_a_lock_on_the_card_below_does_not_close_the_open_card_above(self):
        """Iliad stacks Part 1.5 over Part 2, so Part 2's lock sits right under Part 1.5's link, in the same column."""
        self.assertEqual(1620, self.pick(self.iliad('1', '1.5')).x)

    def test_the_open_part_is_chosen_over_the_locked_one(self):
        """The page in the screenshots: Part 1 finished and open, Part 2 not enabled yet."""
        picked = self.pick(self.card(self.LEFT_CARD, 1) + self.card(self.RIGHT_CARD, 2, locked=True))
        self.assertEqual(self.LEFT_CARD, picked.x)

    def test_a_part_with_nothing_cleared_is_passed_over(self):
        """A `Supply 0%` card has no stage that offers Auto, so the part behind it is the one to run."""
        later = [self.text(self.RIGHT_CARD, 'Chiral Redundancy - Part 2'), self.text(self.RIGHT_CARD, 'Supplies 0%')]
        self.assertEqual(self.LEFT_CARD, self.pick(self.card(self.LEFT_CARD, 1) + later).x)
        # The same card with OCR reading the percentage as a box of its own, the way the emulator read Iliad's "Supply" and "100%".
        split = later[:1] + [self.text(self.RIGHT_CARD, 'Supplies'), Box(self.RIGHT_CARD + 196, 902, 40, 30, name='0%')]
        self.assertEqual(self.LEFT_CARD, self.pick(self.card(self.LEFT_CARD, 1) + split).x)


class _EventPage:
    """A stand-in for the daily task, scripted with which layout the event uses and how many presses its fade-in eats.

    Borrows the real methods for the same reason `_CardScreen` does. `supply_entry` is stubbed out rather than driven, since which box it picks is already
    covered by `TestSuppliesLink` - what is under test here is what happens to the press afterwards.
    """

    open_supply_map = GlobalDailyTask.open_supply_map
    press_supply_tab = GlobalDailyTask.press_supply_tab
    press_until = BaseGlobalTask.press_until
    wait_page = BaseGlobalTask.wait_page
    # Referenced by `open_supply_map` as the thing to wait on. The stubbed `wait_until` below never calls it.
    supply_entry = GlobalDailyTask.supply_entry

    def __init__(self, parts=True, animating_presses=0, entry_found=True):
        self.parts = parts
        self.animating_presses = animating_presses
        self.entry_found = entry_found
        self.on_supply_map = False
        self.presses = 0
        self.card_clicks = 0
        self.settled = 0
        self.logged = []
        self.box = types.SimpleNamespace(bottom_right=None)

    def box_of_screen(self, *args):
        return None

    def wait_until(self, condition, time_out=0):
        """Stand in for the landing page read, as `supply_entry` answers it: the box and whether it is a part card's link."""
        if not self.entry_found:
            return None
        return Box(433, 954, 120, 30, name='Supplies 0%' if self.parts else 'Supply'), self.parts

    def click(self, box, **kwargs):
        self.card_clicks += 1

    def wait_click_ocr(self, match=None, box=None, time_out=0, **kwargs):
        self.presses += 1
        # A press landing while the page is still fading in is accepted by nothing, and the map behind it
        # stays on Story.
        if self.animating_presses > 0:
            self.animating_presses -= 1
        else:
            self.on_supply_map = True
        return [Box(1809, 1043, 100, 30, name='Supply')]

    def wait_ocr(self, match=None, box=None, time_out=0, **kwargs):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        if match is daily.SUPPLY and self.on_supply_map:
            return [Box(900, 83, 120, 40, name='Supply')]
        return []

    def sleep(self, seconds):
        self.settled += seconds

    def log_info(self, message, notify=False):
        self.logged.append(message)


class TestSupplyMapArrival(unittest.TestCase):
    """A part opens on its Story map, and the Supply tab beside it is drawn while that map is still fading in.

    A press during the fade is accepted by nothing, so the flow went on to read the Story map's own stage codes, ran the first of those, and found no Auto
    button on it - having spent the trip without saying anything was wrong.
    """

    def test_a_press_eaten_by_the_fade_in_is_repeated(self):
        """The reported bug: the tab was pressed 0.38s after the part card opened, and the Story map stayed put."""
        page = _EventPage(animating_presses=1)
        self.assertTrue(page.open_supply_map())
        self.assertEqual(2, page.presses, 'the swallowed press was never followed by another')


def _stage_row(*labels):
    """Boxes along the Supply map's stage row, the way OCR reads them.

    Args:
        *labels: (name, x) pairs, x being the box's left edge in a 1920-wide frame.

    Returns:
        A list of Boxes at the height Iliad's labels sit.
    """
    return [Box(x, 511, 20 * len(name), 34, name=name) for name, x in labels]


# What the release run on Nov 23 read on Iliad Part 1's Supply map: KF-1-3 as "KE-", KF-1-4 not at all, and KF-1-5 split in two.
RELEASE_SUPPLY_READ = _stage_row(('2', 6), ('KE-', 389), ('KF-', 1312), ('5', 1390))
# The four looks a live flow check took at the same map, in order. KF-1-4 read whole on the last two, KF-1-5 never did.
LIVE_SUPPLY_READS = [
    _stage_row(('2', 6), ('KE', 389), ('KF-1-', 848), ('KF-', 1312), ('5', 1390)),
    _stage_row(('2', 6), ('KE.', 389), ('米米', 732), ('KF-1-', 848), ('KF-', 1312), ('5', 1390)),
    _stage_row(('2', 6), ('KE', 389), ('米米', 732), ('KF-1-4', 848), ('KF-', 1312), ('5', 1390)),
    _stage_row(('2', 6), ('KE', 389), ('KF-1-4', 848), ('KF-', 1312), ('5', 1390)),
]


class _SupplyMap:
    """A stand-in for the daily task on an event's Supply map, scripted with what each look at the stage row reads.

    Borrows the real `last_supply_stage`. Each look takes the next read off the script, and the last one repeats, as a map that has stopped would.
    """

    last_supply_stage = GlobalDailyTask.last_supply_stage
    width = 1920

    def __init__(self, *looks):
        self.looks = list(looks)
        self.reads = 0
        self.swipes = 0

    def box_of_screen(self, *args):
        return None

    def ocr(self, **kwargs):
        boxes = self.looks[min(self.reads, len(self.looks) - 1)]
        self.reads += 1
        return list(boxes)

    def swipe_relative(self, *args, **kwargs):
        self.swipes += 1

    def next_frame(self):
        pass


class TestSupplyStagePick(unittest.TestCase):
    """Iliad's stage labels glitch as they draw, so OCR breaks them apart and reads the same label differently from one look to the next.

    The flow waited for a whole stage code read the same way twice. On Nov 22 and 23 that never happened, and it skipped the event with its tickets
    unspent. When it did happen, the code it got was KF-1-4 and not KF-1-5, the stage it was meant to run.
    """

    def test_a_split_label_is_still_a_stage(self):
        """The release read. No whole code anywhere on it, and KF-1-5's first piece is still where the stage is."""
        stage = _SupplyMap(RELEASE_SUPPLY_READ).last_supply_stage()
        self.assertIsNotNone(stage, 'no stage found on a map that showed three')
        self.assertEqual(1312, stage.x)

    def test_the_last_stage_wins_when_only_an_earlier_one_reads_whole(self):
        """The live flow check. It ran KF-1-4 because that was the only code that read whole twice."""
        stage = _SupplyMap(*LIVE_SUPPLY_READS).last_supply_stage()
        self.assertEqual(1312, stage.x, f'picked {stage.name!r} at {stage.x}, not KF-1-5')

    def test_a_map_that_scrolls_is_followed_to_its_end(self):
        """A map that opens part way along moves under the swipe, and the stage it settles on is the last one."""
        start = _stage_row(('KF-1-1', 388), ('KF-1-2', 848), ('KF-1-3', 1312))
        end = _stage_row(('KF-1-3', 160), ('KF-1-4', 620), ('KF-1-5', 1080))
        game = _SupplyMap(start, end, end)
        stage = game.last_supply_stage()
        self.assertEqual('KF-1-5', stage.name)
        self.assertEqual(2, game.swipes)


class _ModeEntry:
    """A stand-in for the task, scripted with whether the mode's rail entry is already on screen.

    Borrows the real method for the same reason `_Commissions` does. Coordinates come from a real 1920x1080 capture of the Regular Commissions rail.
    """

    open_commission_mode = BaseGlobalTask.open_commission_mode

    def __init__(self, on_rail=False, navigates=True, entry_after_navigating=True):
        """Build the stand-in.

        Args:
            on_rail: Whether the entry is already showing, as it is when another mode's card is up.
            navigates: Whether the navigation to Regular Commissions succeeds.
            entry_after_navigating: Whether the entry is there once the navigation has run.
        """
        self.on_rail = on_rail
        self.navigates = navigates
        self.entry_after_navigating = entry_after_navigating
        self.actions = []
        self.box = types.SimpleNamespace(left=None)

    def ocr(self, match=None, box=None, **kwargs):
        self.actions.append('probe')
        return [Box(66, 350, 290, 80, name='Peak Value')] if self.on_rail else []

    def click(self, box, after_sleep=0):
        self.actions.append('click')

    def open_regular_commissions(self):
        self.actions.append('commissions')
        return self.navigates

    def wait_click_ocr(self, match=None, box=None, **kwargs):
        self.actions.append('rail')
        return Box(66, 350, 290, 80, name='Peak Value') if self.entry_after_navigating else None


class TestCommissionModeEntry(unittest.TestCase):
    """Every mode in Regular Commissions shares one rail, so a flow that ends on another mode's card is already looking at its own entry.

    Boss Fight finding its attempts spent used to go home and walk the whole navigation back, eight seconds to reach a rail that never left the screen.
    """

    def test_an_entry_already_on_screen_is_clicked_where_it_stands(self):
        entry = _ModeEntry(on_rail=True)
        self.assertTrue(entry.open_commission_mode(re.compile('Peak Value')))
        self.assertEqual(['probe', 'click'], entry.actions)

    def test_an_entry_that_is_not_showing_is_reached_through_the_navigation(self):
        entry = _ModeEntry(on_rail=False)
        self.assertTrue(entry.open_commission_mode(re.compile('Peak Value')))
        self.assertEqual(['probe', 'commissions', 'rail'], entry.actions)


class _Tickets:
    """A stand-in for the task, scripted with what the ticket corner reads on each successive look."""

    no_event_tickets = GlobalDailyTask.no_event_tickets

    def __init__(self, *readings):
        self.readings = list(readings)
        self.looks = 0

    def event_tickets(self):
        self.looks += 1
        return self.readings.pop(0)

    def sleep(self, seconds):
        pass

    def log_info(self, message, notify=False):
        pass


class TestEmptyTicketCount(unittest.TestCase):
    """0 is the only count that stops the run, and it is also what the corner reads while it is still drawing itself.

    A run once read the corner 18ms after the page's first word appeared, took the 0, and reported an event with tickets left as a normal empty day.
    """

    def test_a_zero_caught_mid_draw_is_not_acted_on(self):
        """The reported bug: the corner had not finished drawing, and the second look reads what is really there."""
        page = _Tickets(0, 3)
        self.assertFalse(page.no_event_tickets())
        self.assertEqual(2, page.looks)


class TestGoHomePolling(unittest.TestCase):
    """The home button is not on every screen, and each look for it costs up to three OCR passes.

    Polling flat out spent the whole window re-reading a screen that could not change until something was pressed, which reads in the log as the bot hanging.
    """

    def go_home(self, is_main_results):
        base = importlib.import_module('src.global.BaseGlobalTask')
        looks = []

        def is_main(esc=True):
            looks.append(esc)
            return is_main_results.pop(0) if is_main_results else False

        clock = {'now': 0.0}
        task = types.SimpleNamespace(info_set=mock.Mock(), click_relative=mock.Mock(), log_info=mock.Mock(),
                                     ensure_main=mock.Mock(), is_main=is_main,
                                     sleep=mock.Mock(side_effect=lambda seconds: clock.__setitem__('now', clock['now'] + seconds)), pick=_OnPC().pick)
        with mock.patch.object(base.time, 'time', lambda: clock['now']):
            base.BaseGlobalTask.go_home(task)
        return task, looks

    def test_it_stops_as_soon_as_the_button_takes(self):
        task, looks = self.go_home([True])
        self.assertEqual(1, len(looks))
        task.ensure_main.assert_not_called()

    def test_every_press_goes_in_before_the_screen_is_checked(self):
        """A flow ending on a reward screen has its first press swallowed dismissing it.

        Checking in between would spend a whole poll window on a screen that cannot have moved, so the presses go in together and the screen is read once
        afterwards. The spare press costs nothing on the home screen, where the button's spot is empty.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        task, looks = self.go_home([True])
        self.assertEqual(base.HOME_BUTTON_PRESSES, task.click_relative.call_count, 'both presses should fire whether or not the first one took')
        self.assertEqual(1, len(looks), 'the screen should be read after the presses, not between them')
        task.ensure_main.assert_not_called()

    def test_the_poll_never_presses_escape(self):
        """Escape here would back out of the screen the home button was meant to leave from, racing it."""
        _, looks = self.go_home([])
        self.assertTrue(all(esc is False for esc in looks), 'the home-button poll must be a pure query')


class TestRegionHiding(unittest.TestCase):
    """Hiding a task means wrapping its `post_init`, and each class must be wrapped in its own right.

    Every task in `VerifyTasks` subclasses a composed task. A marker read through the bases reports the subclasses as already wrapped, so they keep their
    inherited `post_init` and stay visible in the region they do not belong to.
    """

    def region(self):
        return importlib.import_module('src.region')

    def test_a_subclass_of_a_wrapped_class_is_not_reported_hidden(self):
        """Without this, every single-flow task is skipped and shows up in the wrong region."""
        region = self.region()

        class Parent:
            pass

        setattr(Parent, region.HIDDEN_MARKER, True)

        class Child(Parent):
            pass

        self.assertFalse(region.already_hidden(Child))


class TestStartLock(unittest.TestCase):
    """A second Start while a task runs used to queue silently behind it, so the other Starts are greyed out instead."""

    def start_lock(self):
        return importlib.import_module('src.start_lock')

    def row(self, task, tasks, is_trigger=False):
        """A stand-in task row whose task can see every task in `tasks`."""
        task.executor = types.SimpleNamespace(onetime_tasks=tasks)
        button = None if is_trigger else mock.Mock(**{'toolTip.return_value': 'Start'})
        return types.SimpleNamespace(is_trigger=is_trigger, task=task, action_button=button)

    def detail(self, task, tasks, is_trigger=False):
        """A stand-in detail pane showing `task`, whose task can see every task in `tasks`."""
        if task is not None:
            task.executor = types.SimpleNamespace(onetime_tasks=tasks)
        return types.SimpleNamespace(is_trigger=is_trigger, task=task, run_button=mock.Mock())

    def drawn(self, wrapper, widget):
        """Run a wrapped `refresh` over `widget`. Translation is left as a pass-through."""
        original = mock.Mock()
        with mock.patch.object(self.start_lock(), 'og', types.SimpleNamespace(app=types.SimpleNamespace(tr=lambda key: key))):
            wrapper(original)(widget)
        original.assert_called_once_with(widget)

    def drawn_row(self, row):
        """Run the wrapped `TaskRow.refresh` over `row` and return its button."""
        self.drawn(self.start_lock()._locking_row_refresh, row)
        return row.action_button

    def test_another_running_task_locks_the_row(self):
        idle, running = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=True, name='Global Daily')
        button = self.drawn_row(self.row(idle, [idle, running]))
        button.setEnabled.assert_called_once_with(False)
        button.setToolTip.assert_called_once_with('Global Daily is running. Stop it first.')

    def test_nothing_running_unlocks_the_row_and_keeps_its_tooltip(self):
        """The framework has just set the row's own tooltip, so unlocking must not blank it."""
        idle, other = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=False)
        button = self.drawn_row(self.row(idle, [idle, other]))
        button.setEnabled.assert_called_once_with(True)
        button.setToolTip.assert_called_once_with('Start')


class TestRegionExtras(unittest.TestCase):
    """Upstream's own tabs and trigger tasks are for the CN client, so a Global install should not show them."""

    def config(self):
        return {
            'onetime_tasks': [['src.tasks.DailyTask', 'DailyTask']],
            'trigger_tasks': [['src.tasks.TemplateMonitorTask', 'TemplateMonitorTask']],
            'custom_tabs': [['src.gui.AccountConfigTab', 'AccountConfigTab'], ['src.gui.ImportantNoticesTab', 'ImportantNoticesTab']],
            'window_size': {'width': 1200, 'height': 800, 'min_width': 600, 'min_height': 450},
            'windows': {'interaction': ['GfInteraction', 'Genshin']},
            'links': {
                'default': {'github': 'https://github.com/alicejump/ok-gf2', 'faq': 'https://github.com/alicejump/ok-gf2', 'discord': 'https://discord.gg/x'},
                'zh_CN': {'github': 'https://github.com/alicejump/ok-gf2'},
            },
        }

    def applied(self, region_name):
        region = importlib.import_module('src.region')
        config = self.config()
        with region_selected(region_name):
            region.apply_region(config)
        return config

    def test_global_drops_the_cn_trigger_tasks(self):
        self.assertEqual([], self.applied('Global')['trigger_tasks'])

    def test_upstreams_tabs_are_dropped_in_either_region(self):
        """Both are built on `ok.gui` and qfluentwidgets, which ok-script 3 removed, so registering either crashes the app at startup."""
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertEqual([], self.applied(region_name)['custom_tabs'])


class TestEverythingRegisteredImports(unittest.TestCase):
    """An upstream merge can bring in code for a framework this fork has moved past, and the app only finds out when it builds the page at startup."""

    def registered(self, region_name):
        """Return every `[module, class]` pair the app loads with `region_name` selected, run from a private copy of the real `src/config.py`."""
        with region_selected(region_name):
            config = runpy.run_module('src.config')['config']
        return [config['my_app'], *config['onetime_tasks'], *config['trigger_tasks'], *config['custom_tabs']]

    def test_in_either_region(self):
        for region_name in ('Global', 'CN'):
            for module, name in self.registered(region_name):
                with self.subTest(region=region_name, module=module, name=name):
                    self.assertTrue(isinstance(getattr(importlib.import_module(module), name), type))


class TestSwipeRecovery(unittest.TestCase):
    """A refused cursor move during a swipe leaves the mouse button held.

    The framework presses the button, moves, then releases, each through the call that can be refused. A refusal on the way in unwinds past the release, and
    a held button turns every later click into a drag.
    """

    def base(self):
        return importlib.import_module('src.global.BaseGlobalTask')

    def task(self, interaction):
        return types.SimpleNamespace(log_info=mock.Mock(), executor=types.SimpleNamespace(interaction=interaction))

    def test_the_button_is_released(self):
        release = mock.Mock()
        self.base().BaseGlobalTask.release_mouse(self.task(types.SimpleNamespace(mouse_up=release)))
        release.assert_called_once()


class TestCursorContention(unittest.TestCase):
    """The Genshin interaction warps the real cursor onto the game and back around every action.

    Windows refuses that while something else holds the input queue, which is what happens whenever the mouse is in use during a run. It killed a Crew Deck
    walk and an Event Supply swipe outright, on an error that said nothing about the game.
    """

    def base(self):
        return importlib.import_module('src.global.BaseGlobalTask')

    def task(self, cursor_position=(10, 20)):
        """A stand-in with just the parts `despite_cursor_error` and `recover_cursor` touch."""
        interaction = types.SimpleNamespace(cursor_position=cursor_position, unblock_input=mock.Mock())
        return types.SimpleNamespace(
            log_info=mock.Mock(),
            sleep=mock.Mock(),
            executor=types.SimpleNamespace(interaction=interaction),
            recover_cursor=mock.Mock(),
        )

    def cursor_error(self):
        return pywintypes.error(0, 'SetCursorPos', 'No error message is available')

    def raiser(self, error):
        def action():
            raise error
        return action

    def test_a_refused_cursor_move_does_not_stop_the_run(self):
        task = self.task()
        result = self.base().BaseGlobalTask.despite_cursor_error(task, self.raiser(self.cursor_error()), 'send_key')
        self.assertIsNone(result)
        task.recover_cursor.assert_called_once()

    def test_the_action_is_not_repeated(self):
        """The cursor restore runs after the action, so repeating it would press twice or swipe twice."""
        task, calls = self.task(), []

        def action():
            calls.append(1)
            raise self.cursor_error()

        self.base().BaseGlobalTask.despite_cursor_error(task, action, 'send_key')
        self.assertEqual(1, len(calls), 'the action was repeated, which would double a key press')

    def test_the_wrapped_arguments_reach_the_action_untouched(self):
        """`click` has its own `name`, which bound to this wrapper's parameter and raised instead of clicking.

        Every `click_relative` call passes one, so this broke far more than the flow it was noticed in.
        """
        seen = {}

        def action(*args, **kwargs):
            seen['args'], seen['kwargs'] = args, kwargs
            return 'clicked'

        result = self.base().BaseGlobalTask.despite_cursor_error(
            self.task(), action, 'click', 0.1, 0.2, name='Supply', after_sleep=3)
        self.assertEqual('clicked', result)
        self.assertEqual((0.1, 0.2), seen['args'])
        self.assertEqual({'name': 'Supply', 'after_sleep': 3}, seen['kwargs'])


class TestCursorRecovery(unittest.TestCase):
    """What a refused cursor move leaves behind, and how it is put right.

    A click blocks input for its duration and unblocks it only after restoring the cursor, so a restore that throws leaves the keyboard and mouse frozen for
    as long as the app lives. That is the part that must not be missed.
    """

    def base(self):
        return importlib.import_module('src.global.BaseGlobalTask')

    def task(self, cursor_position=(10, 20)):
        interaction = types.SimpleNamespace(cursor_position=cursor_position, unblock_input=mock.Mock())
        return types.SimpleNamespace(log_info=mock.Mock(), sleep=mock.Mock(),
                                     executor=types.SimpleNamespace(interaction=interaction))

    def recover(self, task, set_cursor):
        base = self.base()
        with mock.patch.object(base.win32api, 'SetCursorPos', set_cursor):
            base.BaseGlobalTask.recover_cursor(task, 'click')

    def test_input_is_unblocked_first(self):
        """Left blocked, the user's keyboard and mouse stay frozen until the app exits."""
        task = self.task()
        self.recover(task, mock.Mock())
        task.executor.interaction.unblock_input.assert_called_once()


class TestDailyCounter(unittest.TestCase):
    """Each Crew Deck activity runs once a day, and its prompt says whether it has been used.

    Getting this backwards would either skip an available activity every day, or walk to a spent one and click through screens that do nothing.
    """

    def parse(self, text):
        return importlib.import_module('src.global.GlobalDailyTask').parse_uses_left(text)

    def test_a_prompt_with_no_counter_is_unknown_rather_than_spent(self):
        """Returning 0 here would silently skip the activity every run. None means go ahead and find out."""
        self.assertIsNone(self.parse('Makiatto'))
        self.assertIsNone(self.parse('Tea Time'))


class _Deck(_OnPC):
    """A stand-in for the daily task holding one captured frame, so the icon regions can be read off a real Crew Deck."""

    read_activity_buffs = GlobalDailyTask.read_activity_buffs

    def __init__(self, frame):
        self.frame = frame
        self.logged = []

    def box_of_screen(self, x, y, to_x=1.0, to_y=1.0):
        """The same-ratio half of the framework's own, which is the half a stored frame exercises."""
        height, width = self.frame.shape[:2]
        return relative_box(width, height, x, y, to_x=to_x, to_y=to_y)

    def log_info(self, message, notify=False):
        self.logged.append(message)


# What the Crew Deck settings look like with everything switched on, so a test only states the part it cares about.
DECK_CONFIG = {
    'Tea Time Walk': '0.636-1.25-0.495',
    'Delicious Cuisine Walk': '0.747',
    'Water Flower Walk': '0.948-1.035-3.083',
    'Water Flower': True,
}


class _Trips:
    """A stand-in for the daily task recording which stations the Crew Deck flow actually walked to.

    Borrows the real `crew_deck` the same way `_Activity` borrows its methods, since walking, entering and leaving are all the flow asks of the task and none
    of them need a live executor.
    """

    crew_deck = GlobalDailyTask.crew_deck
    walk_to_station = GlobalDailyTask.walk_to_station
    tally = lambda self, *args: None

    def claim_recreation_points(self):
        # The exits so far, since the claim has to come before the deck is left.
        self.claims.append(self.exits)

    def __init__(self, lit=None, config=None, can_enter=True, opens=True, walkable=True, prompts=(), can_travel=True):
        self.lit = lit or {}
        self.config = config or dict(DECK_CONFIG)
        self.can_enter = can_enter
        self.opens = opens
        self.walkable = walkable
        # Whether each prompt look in turn finds its prompt. Every look past the end of the list finds one.
        self.prompts = list(prompts)
        self.can_travel = can_travel
        self.travels = 0
        self.entries = 0
        self.exits = 0
        self.claims = []
        self.reads = 0
        self.walked = []
        self.opened = []
        self.logged = []

    def info_set(self, key, value):
        pass

    def log_info(self, message, notify=False):
        self.logged.append(message)

    def sleep(self, seconds):
        pass

    def enter_crew_deck(self):
        self.entries += 1
        return self.can_enter

    def leave_crew_deck(self):
        self.exits += 1

    def read_activity_buffs(self):
        self.reads += 1
        return dict(self.lit)

    def press_keys_sequence(self, keys, times, sleep_between=0):
        self.walked.append(keys)

    def in_walkable_deck(self):
        return self.walkable

    def wait_ocr(self, match=None, time_out=0, log=False):
        return ['prompt'] if not self.prompts or self.prompts.pop(0) else None

    def dump_screen(self, label):
        pass

    def fast_travel_to_lounge(self):
        self.travels += 1
        return self.can_travel

    def open_station(self, station, entry):
        self.opened.append(station.label)
        return self.opens


class TestActivityBuffIcons(unittest.TestCase):
    """The bottom-left corner of the walkable deck says which activities have already been used today.

    It says it in icons rather than in words, which is why OCR never saw it - a full-screen read of that view returns the key hints and the station prompt and
    nothing at all for either icon. A lit icon is a filled blue circle and an unlit one is the same circle in grey, so the reading is how much of it is blue.
    """

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def patch(self, colour):
        """A solid patch in the BGR order OpenCV captures in."""
        return np.full((33, 32, 3), colour, dtype=np.uint8)

    def fixture(self, name):
        image = cv2.imread(f'tests/images/{name}.png')
        self.assertIsNotNone(image, f'tests/images/{name}.png should be readable')
        return image

    def test_the_real_icons_read_the_way_they_look(self):
        """Crops of the icon regions taken from kept frames: both lit after the dish, the food one still grey before it."""
        daily = self.daily()
        self.assertTrue(daily.buff_is_lit(self.fixture('crew_deck_drink_buff_lit')))
        self.assertTrue(daily.buff_is_lit(self.fixture('crew_deck_food_buff_lit')))
        self.assertFalse(daily.buff_is_lit(self.fixture('crew_deck_food_buff_unlit')))

    def test_an_unlit_icon_over_a_blue_lit_room_is_not_lit(self):
        """The regression this whole check nearly failed on.

        The end of the deck the character spawns at is lit blue-grey, and the icon's container is translucent over whatever is behind it. Both icons in this
        frame are plainly grey, and both measured as blue enough to count - the food one skipped its station for the day, and the drink one came within a
        percent of doing the same.
        """
        daily = self.daily()
        self.assertFalse(daily.buff_is_lit(self.fixture('crew_deck_food_buff_unlit_lounge')), 'the food icon here is grey')
        self.assertFalse(daily.buff_is_lit(self.fixture('crew_deck_drink_buff_unlit_lounge')), 'the drink icon here is grey')

    def test_the_regions_land_on_the_icons_at_another_window_size(self):
        """The fractions were measured off a 1920x1080 capture. This frame is the same deck at 1280x720, so a region that only works at one size fails here."""
        deck = _Deck(self.fixture('crew_deck_drink_buff_only'))
        self.assertEqual({'Tea Time': True, 'Delicious Cuisine': False}, deck.read_activity_buffs())

    def test_a_missing_frame_reads_as_unknown_rather_than_down(self):
        """An empty answer walks every station, which is the old behaviour. Answering False for each would skip the lot."""
        self.assertEqual({}, _Deck(None).read_activity_buffs())


class TestWaterFlowerStation(unittest.TestCase):
    """The flower is the one station with nothing at the entrance to say it is already done.

    Tea Time and Delicious Cuisine both light an icon in the corner, so a spent one costs a look rather than a trip. Watering grants no buff and lights
    nothing, so the only thing that says the flower is watered is the counter on its own screen, which sits behind the walk.
    """

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def station(self):
        found = [station for station in self.daily().STATIONS if station.label == 'Water Flower']
        self.assertEqual(1, len(found), 'STATIONS should hold exactly one Water Flower entry')
        return found[0]

    def test_every_station_toggle_names_a_setting_that_exists(self):
        """A toggle with no setting behind it reads as off on every run, so the station silently never happens and nothing says why."""
        daily = self.daily()
        defined = {key for key, _, _ in daily.STATION_TOGGLES}
        for station in daily.STATIONS:
            if station.toggle is not None:
                self.assertIn(station.toggle, defined, f'{station.label} names a toggle no setting defines')

    def test_it_is_gated_behind_a_setting_that_starts_off(self):
        """The pot has to be moved to the Hangar Passage by hand first, so this cannot be on for people who have not done that."""
        toggle = self.station().toggle
        self.assertIsNotNone(toggle, 'Water Flower needs a setting to gate it')
        defaults = {key: default for key, default, _ in self.daily().STATION_TOGGLES}
        self.assertIs(False, defaults[toggle], 'the pot has to be moved by hand, so this cannot default to on')


class TestCrewDeckTrips(unittest.TestCase):
    """Walking to a station is the expensive part, and the prompt that says it is spent only appears once the walk has been paid for.

    The buff icons say the same thing from the entrance, so the flow reads them once per visit and skips the trips they rule out. Skipping never moves the
    character, so the next station carries on from the same entry rather than backing out and coming in again.
    """

    def test_both_buffs_up_costs_one_entry_and_no_walking(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': True}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual(1, task.entries)
        self.assertEqual([], task.walked)
        self.assertEqual([], task.opened)
        self.assertEqual(1, task.exits, 'the deck still has to be left once')
        self.assertEqual([0], task.claims, 'the rewards are claimed even with nothing to walk to, and from inside the deck')

    def test_no_buffs_up_walks_to_both_inside_one_entry(self):
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual(['Tea Time', 'Delicious Cuisine'], task.opened)
        self.assertEqual(1, task.entries, 'the walk back to the entrance replaces leaving and coming in again between stations')
        self.assertEqual(1, task.reads, 'the icons are read once for the run, not once per entry')


class _Flower(_OnPC):
    """A stand-in for the daily task showing a scripted flower screen, recording what the watering flow clicks.

    Borrows the real methods the way the other Crew Deck harnesses do, since nothing here needs a live executor - the flow only reads one counter, clicks one
    button, and backs out.
    """

    water_flower = GlobalDailyTask.water_flower
    uses_left = GlobalDailyTask.uses_left
    close_flower_screen = GlobalDailyTask.close_flower_screen
    confirm_watered = GlobalDailyTask.confirm_watered

    def claim_planting_rewards(self):
        self.steps.append(('claim', list(self.clicked)))

    def tend_flower(self):
        self.steps.append(('tend', list(self.clicked)))

    def __init__(self, counter='0/1', has_button=True, walkable_after=0, after='1/1', covered=False):
        self.counter = counter
        # What the counter reads once Water has been pressed.
        self.after = after
        # Whether the Water button has gone once it has been pressed, which is what a screen covering it looks like.
        self.covered = covered
        self.counter_reads = 0
        self.has_button = has_button
        self.walkable_after = walkable_after
        self.clicked = []
        # The claim and tending steps in order, each with what had been clicked by then.
        self.steps = []
        self.backs = 0
        self.logged = []
        self.dumped = []

    def log_info(self, message, notify=False):
        self.logged.append(message)

    def sleep(self, seconds):
        pass

    def dump_screen(self, name):
        self.dumped.append(name)

    def box_of_screen(self, *fractions):
        return fractions

    def ocr(self, box=None, match=None, **kwargs):
        if match is not None:
            return [] if self.covered else [Box(1500, 540, 100, 40, name='Water')]
        self.counter_reads += 1
        return [Box(1500, 650, 60, 30, name=self.counter)] if self.counter else []

    def in_walkable_deck(self):
        return self.backs >= self.walkable_after

    def back(self, after_sleep=0):
        self.backs += 1

    def wait_until(self, condition, time_out=0):
        return condition()

    def wait_click_ocr(self, match=None, box=None, time_out=0, **kwargs):
        if not self.has_button:
            return None
        self.clicked.append('Water')
        self.counter = self.after
        return Box(1500, 540, 100, 40, name='Water')


class _Shop(_OnPC):
    """A stand-in for the daily task on the shop's tab strip, recording which tabs get opened."""

    shopping = GlobalDailyTask.shopping
    tab_has_badge = GlobalDailyTask.tab_has_badge
    info_set = lambda self, *args: None
    tally = lambda self, *args: None
    width = 1920
    height = 1080

    def __init__(self, strip, labels=(('Treasured Gift Pack', 610, 224), ('Regular Gift Pack', 892, 198)), free_on=()):
        self.frame = None
        if strip is not None:
            self.frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            image = cv2.imread(f'tests/images/{strip}.png')
            assert image is not None, strip
            self.frame[:image.shape[0]] = image
        self.labels = [Box(x, 127, width, 27, name=name) for name, x, width in labels]
        self.free_on = list(free_on)
        self.opened = []
        self.logged = []
        self.dumped = []
        self.homes = 0
        self.parked = False
        self.config = {}
        self.box = types.SimpleNamespace(top=(0, 0, 1, 0.5), right=None, left=None)

    def log_info(self, message, notify=False):
        self.logged.append(message)

    def dump_screen(self, name):
        self.dumped.append(name)

    def click_ocr_word(self, *args, **kwargs):
        return True

    def press_until(self, *args, **kwargs):
        return True

    def wait_ocr(self, match=None, box=None, time_out=0, **kwargs):
        return find_boxes_by_name(self.labels, match) or None

    def calculate_color_percentage(self, color, box):
        return calculate_color_percentage(self.frame, color, box)

    def sleep(self, seconds):
        pass

    def click_box_by_match_position(self, found, match, after_sleep=0):
        self.opened.append(found[0].name)

    def claim_free_box(self, name):
        if self.opened and self.opened[-1] in self.free_on:
            self.free_on.remove(self.opened[-1])
            return True
        return False

    def go_home(self):
        self.homes += 1


class TestShopTabBadges(unittest.TestCase):
    """A tab with something to claim carries an orange badge, so a tab without one is not worth the five seconds of opening it."""

    def test_only_the_badged_tab_is_opened(self):
        """The live run behind this: Treasured opened and read for three seconds, with the badge plainly on Regular."""
        task = _Shop('shop_tabs_regular_badged', free_on=['Regular Gift Pack'])
        task.shopping()
        self.assertEqual(['Regular Gift Pack'], task.opened)
        self.assertIn('claimed 1 free supply box(es)', task.logged)

    def test_with_no_frame_the_tab_is_opened_anyway(self):
        """Unknown is not empty. Skipping on a missing frame would quietly lose both free boxes."""
        task = _Shop(None)
        task.shopping()
        self.assertEqual(['Treasured Gift Pack', 'Regular Gift Pack'], task.opened)


class _WishlistEntry:
    """A stand-in for the daily task about to open the Wishlist, scripted with whether the shop is already up and showing its Wishlist button.

    Borrows the real `open_wishlist`, and records each step so the route taken can be checked.
    """

    open_wishlist = GlobalDailyTask.open_wishlist

    def __init__(self, parked=False, showing=False):
        """Build the stand-in.

        Args:
            parked: Whether Claim Free Packs left the shop up for this flow.
            showing: Whether the Wishlist button is on screen right now.
        """
        self.parked = parked
        self.showing = showing
        self.actions = []
        self.box = types.SimpleNamespace(right=None, bottom_left=None)

    def ocr(self, match=None, box=None, **kwargs):
        self.actions.append('probe')
        return [Box(60, 1000, 120, 30, name='Wishlist')] if self.showing else []

    def click(self, box, after_sleep=0):
        self.actions.append('wishlist')

    def log_info(self, message, notify=False):
        pass

    def go_home(self):
        self.actions.append('home')
        self.parked = False

    def click_ocr_word(self, match, **kwargs):
        self.actions.append('wishlist' if match.search('Wishlist') else 'shop')
        return Box(60, 1000, 120, 30, name='Wishlist')


class TestShopToWishlist(unittest.TestCase):
    """Claim Free Packs and Buy Wishlist Items both happen in the shop, so the first leaves it open for the second instead of going home in between."""

    def test_the_wishlist_opens_from_the_shop_it_was_left_in(self):
        entry = _WishlistEntry(parked=True, showing=True)
        self.assertTrue(entry.open_wishlist())
        self.assertEqual(['probe', 'wishlist'], entry.actions)

    def test_a_parked_shop_without_the_button_falls_back_to_the_home_route(self):
        """A popup left over from a claim can hide the button. Going home clears it, and that is no worse than before."""
        entry = _WishlistEntry(parked=True, showing=False)
        self.assertTrue(entry.open_wishlist())
        self.assertEqual(['probe', 'home', 'shop', 'wishlist'], entry.actions)


class TestWaterFlower(unittest.TestCase):
    """Watering is the one activity with no scene behind it - the counter under the button simply ticks over.

    That is also the only thing that says the flower has been watered today, since watering grants no buff and lights nothing at the entrance.
    """

    def test_it_waters_when_the_day_is_unspent(self):
        task = _Flower(counter='0/1')
        self.assertTrue(task.water_flower())
        self.assertEqual(['Water'], task.clicked)
        self.assertEqual([('claim', []), ('tend', ['Water'])], task.steps)

    def test_it_does_not_water_twice_in_a_day(self):
        """The counter reads used-of-allowed, the same way the station prompts do, so 1/1 means today's watering is already gone."""
        task = _Flower(counter='1/1')
        self.assertTrue(task.water_flower())
        self.assertEqual([], task.clicked, 'clicking a spent Water button spends the trip through its screens for nothing')

    def test_a_press_that_did_not_take_is_reported_rather_than_assumed_done(self):
        """It used to log "watered" straight after the click. A press the game swallowed then read as a watered flower and nothing said otherwise."""
        task = _Flower(counter='0/1', after='0/1')
        self.assertFalse(task.water_flower())
        self.assertTrue(task.dumped, 'the screen that did not take the press should be kept')

    def test_it_keeps_pressing_while_the_animation_swallows_escape(self):
        """Watering plays an animation that eats Escape for several seconds, so the press that closes the screen is rarely the first one.

        A live run spent its whole budget inside that animation and returned having closed nothing, leaving the flower screen up for the next step to trip
        over. Nothing said so, because the answer was never looked at.
        """
        task = _Flower(walkable_after=3)
        task.water_flower()
        self.assertEqual(3, task.backs)


class _Drink:
    """A stand-in for the daily task on the Tea Time drink screen, scripting whether each press of Make raises its confirmation."""

    make_drink = GlobalDailyTask.make_drink

    def __init__(self, confirms=(True,), make_shown=None):
        # One entry per press of Make, saying whether the confirmation came up after it.
        self.confirms = list(confirms)
        # How many looks find Make on screen. None keeps it there for good.
        self.make_shown = make_shown
        self.dialog = False
        self.pressed = []
        self.dumped = []
        self.finished = False
        self.box = types.SimpleNamespace(bottom_right=None, bottom=None)

    def log_info(self, message, notify=False):
        pass

    def dump_screen(self, name):
        self.dumped.append(name)

    def finish_activity(self, label, topics=False):
        self.finished = True
        self.topics = topics

    def wait_click_ocr(self, match=None, **kwargs):
        if match is importlib.import_module('src.global.GlobalDailyTask').MAKE:
            if self.make_shown is not None and self.pressed.count('Make') >= self.make_shown:
                return None
            self.pressed.append('Make')
            self.dialog = self.confirms.pop(0) if self.confirms else False
            return [Box(1700, 950, 100, 40, name='Make')]
        if not self.dialog:
            return None
        self.pressed.append('Confirm')
        return [Box(1100, 750, 100, 40, name='Confirm')]


class TestMakeDrink(unittest.TestCase):
    """Make raises a Caution dialog, and nothing is made until its Confirm is pressed.

    Upstream saw the press on Make not take on the CN client, with Alt left held after the Alt-click in. Giving up there lost the day's drink, and the
    buff with it, for want of one more press.
    """

    def test_a_drink_confirmed_on_the_first_press(self):
        task = _Drink(confirms=(True,))
        self.assertTrue(task.make_drink())
        self.assertEqual(['Make', 'Confirm'], task.pressed)
        self.assertTrue(task.finished)

    def test_it_stops_after_the_second_press(self):
        """A screen that ignores two presses will ignore a third, and the frame is what says why."""
        task = _Drink(confirms=(False, False, True))
        self.assertFalse(task.make_drink())
        self.assertEqual(['Make', 'Make'], task.pressed)
        self.assertTrue(task.dumped)

    def test_it_does_not_press_again_once_make_has_gone(self):
        """No Make on screen means the screen moved on to something else, and pressing where it was would land on whatever that is."""
        task = _Drink(confirms=(False,), make_shown=1)
        self.assertFalse(task.make_drink())
        self.assertEqual(['Make'], task.pressed)
        self.assertTrue(task.dumped)


class _Dialogs:
    """A stand-in for a task clicking through story dialogue, fed one scripted OCR read per pass and counting taps on the skip corner."""

    skip_dialogs = BaseGlobalTask.skip_dialogs
    _is_loading_frame = BaseGlobalTask._is_loading_frame

    def __init__(self, frames):
        # One OCR read per pass. The end screen follows the last of them.
        self.frames = list(frames)
        self.taps = 0

    def info_set(self, key, value):
        pass

    def ocr(self):
        return self.frames.pop(0) if self.frames else [Box(100, 100, 80, 30, name='Home')]

    def find_boxes(self, boxes, match=None, boundary=None):
        return find_boxes_by_name(boxes, match)

    def click_relative(self, x, y):
        self.taps += 1

    def sleep(self, seconds):
        pass

    def next_frame(self):
        pass


class TestSkipDialogsLoading(unittest.TestCase):
    """The skip corner is tapped blind whenever nothing else on screen is recognised.

    Upstream found that tapping it on a loading frame lands on whatever draws there next, which hung a battle settlement on the CN client.
    """

    END = re.compile(r'^Home$')

    def test_loading_frames_are_waited_out_rather_than_tapped(self):
        frames = [[], [Box(900, 1000, 60, 30, name='45%')], [Box(900, 1000, 120, 30, name='Loading...')]]
        task = _Dialogs(frames)
        self.assertTrue(task.skip_dialogs([self.END], time_out=5))
        self.assertEqual(0, task.taps)

    def test_a_dialogue_frame_is_still_tapped(self):
        task = _Dialogs([[Box(400, 900, 600, 40, name='We should get moving before they find us.')]])
        self.assertTrue(task.skip_dialogs([self.END], time_out=5))
        self.assertEqual(1, task.taps)


class TestWaterScreenRegions(unittest.TestCase):
    """The flower screen draws Water and Fertilize side by side, each a round button with a counter underneath reading exactly the same shape.

    Nothing on this screen can be told apart by its text, so both regions are measured. A band that drifts right answers with the fertilizer's count, and one
    that drifts down finds the word Water where a number should be. Neither shows up as an error - they just read the wrong thing.
    """

    # Where the Fertilize column starts, measured off the same 1920x1080 capture. Nothing water-related may reach it.
    FERTILIZE_LEFT_EDGE = 0.88

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def bands(self):
        daily = self.daily()
        return {'button': daily.WATER_BUTTON_BAND, 'counter': daily.WATER_COUNTER_BAND}

    def test_neither_region_reaches_the_fertilize_column(self):
        """Fertilize's own counter reads 0/1 too, and taking it for the water one would skip watering on any day the user has no fertilizer."""
        for name, band in self.bands().items():
            self.assertLess(band[2], self.FERTILIZE_LEFT_EDGE, f'the {name} region overlaps the Fertilize column')


class TestCrewDeckChaining(unittest.TestCase):
    """Stations share one visit, walking back to the entrance between them instead of leaving and coming in again.

    Every walk is timed from the entrance, so the character has to be standing there before the next one starts. Walking back costs a few seconds of held
    keys. Leaving and re-entering costs two screen loads, which is what this replaces. The catch is that position is then only ever known by dead reckoning,
    so anything that casts doubt on it - a walk that did not land, a deck that is not walkable - falls back on re-entering, which is the one way to be sure.
    """

    def test_the_walk_back_undoes_the_walk_out(self):
        """Tea Time walks left-forward-right, so it comes home left-back-right before the kitchen walk starts."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual([['a', 'w', 'd'], ['a', 's', 'd'], ['s', 'd']], task.walked)

    def test_a_station_that_never_opened_re_enters_instead_of_walking_back(self):
        """An activity that did not finish leaves the character somewhere unknown, and reversing an unknown position compounds the error rather than undoing it."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False}, opens=False)
        task.crew_deck()
        self.assertEqual([['a', 'w', 'd'], ['s', 'd']], task.walked, 'the failed walk is not reversed')
        self.assertEqual(2, task.entries, 're-entering is the only way back to a known position')


class TestCrewDeckWalkRetry(unittest.TestCase):
    """A walk that ends out of reach of its prompt gets one more try, from the Lounge fast travel point the walks are timed from.

    The walk back from Tea Time drifts now and then, which left the kitchen walk starting from the wrong place and the kitchen skipped for the day. Fast
    travel puts the character back on the entrance spot without leaving the deck.
    """

    def test_a_missed_prompt_fast_travels_and_walks_the_same_route_again(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, prompts=[False])
        task.crew_deck()
        self.assertEqual(1, task.travels)
        self.assertEqual(['Delicious Cuisine', 'Water Flower'], task.opened, 'the retried station runs, and the next one still follows')
        self.assertEqual([['s', 'd'], ['s', 'd'], ['a', 'w'], ['d', 's', 'd']], task.walked)
        self.assertEqual(1, task.entries, 'fast travel replaces leaving and coming in again')

    def test_a_second_miss_gives_up_on_that_station_only(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, prompts=[False, False])
        task.crew_deck()
        self.assertEqual(1, task.travels, 'only one retry per station')
        self.assertEqual(['Water Flower'], task.opened)
        self.assertEqual(2, task.entries, 'a station that was never reached still re-enters before the next walk')


class TestFastTravelPatterns(unittest.TestCase):
    """The Lounge header on the fast travel panel sits above entries that also start with the word Lounge."""

    LOUNGE = importlib.import_module('src.global.GlobalDailyTask').LOUNGE

    def test_lounge_never_matches_an_entry_inside_it(self):
        self.assertNotRegex('Lounge Display Wall', self.LOUNGE)


class TestWaterFlowerTrips(unittest.TestCase):
    """The flower is off until someone has moved the pot, and it is the one station a buff icon cannot rule out."""

    def test_the_flower_is_left_alone_while_its_setting_is_off(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': True}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual([], task.walked)
        self.assertEqual([], task.opened)


class TestRewardProgress(unittest.TestCase):
    """The Breakthrough card says up front whether anything is left to collect.

    Every box below is what OCR actually returned for this screen, including the row of three counters arriving as one merged box with a stray character in
    it, and the sidebar sitting level with the card's reward row.
    """

    def base(self):
        return importlib.import_module('src.global.BaseGlobalTask')

    def screen_boxes(self):
        return [
            # The sidebar, level with the card and further left than anything on it.
            Box(70, 145, 194, 26, name='Expansion Drills'),
            Box(95, 180, 120, 24, name='40/4018/40'),
            Box(70, 250, 122, 26, name='Boss Fight'),
            Box(70, 285, 120, 22, name='Attempts: 3/3'),
            Box(70, 412, 210, 22, name='Frenzy Level: 54/120'),
            Box(70, 487, 200, 22, name='Purification Credits: 4600/3800'),
            # The Breakthrough card.
            Box(413, 262, 293, 18, name='Reward Progress-Deep Layer'),
            Box(413, 292, 407, 24, name='24/24 112/112 m168/168'),
            Box(413, 344, 84, 18, name='Bounties'),
            Box(413, 379, 40, 24, name='0/4'),
            # The Phase Clash card below it.
            Box(413, 612, 148, 18, name='Reward Details'),
            Box(437, 645, 40, 24, name='0/1'),
            Box(413, 694, 200, 18, name='Purification Credits'),
            Box(413, 728, 130, 30, name='4600/3800'),
        ]

    def read(self, boxes):
        """Run the real `read_counter_under` over the given boxes.

        The stand-in borrows the framework's own `find_boxes` rather than approximating it. An approximation here ignored the boundary argument entirely,
        which is the very thing that keeps the sidebar's counters out, so the test agreed with code that would have failed against the game.

        Args:
            boxes: The text to pretend was read off the screen.

        Returns:
            Whatever `read_counter_under` made of it.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        task = types.SimpleNamespace(height=1080, width=1920, ocr=lambda **kwargs: boxes)
        task.find_boxes = lambda *args, **kwargs: BaseTask.find_boxes(task, *args, **kwargs)
        return BaseGlobalTask.read_counter_under(task, daily.REWARD_PROGRESS)

    def test_it_reads_the_first_counter_out_of_the_merged_row(self):
        """OCR returns "24/24 112/112 m168/168" as one box, which is not a counter on its own."""
        self.assertEqual((24, 24), self.read(self.screen_boxes()))

    def test_the_bounties_counter_below_is_not_picked_up(self):
        """`Bounties 0/4` is on the same card and would read as "nothing collected" forever."""
        boxes = [b for b in self.screen_boxes() if '24/24' not in b.name]
        self.assertIsNone(self.read(boxes), 'reached past the reward row into the next heading')


class TestSingleFlowConfig(unittest.TestCase):
    """A single-flow task should offer the settings its own flow uses, and no others.

    Every one of them once carried the Crew Deck walk timings, because stripping a flow's toggle left the settings nested under it behind. They did nothing
    on a task that never walks anywhere.
    """

    def strip(self, flow):
        """Run `_strip_flow_toggles` over a stand-in task and return the settings it would be left with."""
        verify = importlib.import_module('src.global.VerifyTasks')
        daily = importlib.import_module('src.global.GlobalDailyTask')
        task = types.SimpleNamespace(
            flow=flow,
            keeps=(),
            default_config=({key: True for key, _, _ in daily.FLOWS} | {key: default for key, default, _ in daily.WALK_OPTIONS}
                            | {key: default for key, default, _ in daily.STATION_TOGGLES}
                            | {daily.BANNER_SLOTS: daily.BANNER_SLOTS_DEFAULT}),
            config_description={},
            default_config_group={
                'Crew Deck': [key for key, _, _ in daily.WALK_OPTIONS] + [key for key, _, _ in daily.STATION_TOGGLES],
                'Run Event Supply': [daily.BANNER_SLOTS],
            },
        )
        verify._strip_flow_toggles(task, daily.FLOWS)
        return task.default_config

    def test_the_crew_deck_task_keeps_its_station_toggles(self):
        """Water Flower ships off, so the task whose whole job is checking the Crew Deck has to be able to switch it on."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        remaining = self.strip('crew_deck')
        for key, _, _ in daily.STATION_TOGGLES:
            self.assertIn(key, remaining, f'the Crew Deck task needs {key!r} to switch that station on')


class TestNoUndefinedNames(unittest.TestCase):
    """Catches a name that is used but never defined or imported.

    `CREW_DECK` was used by the Crew Deck flow and left out of its import line. Nothing caught it, because no test executes a flow body - the flow navigates
    a live game - so it surfaced only as a NameError mid-run. Reading the bytecode needs no game and covers every flow at once.
    """

    MODULES = ('BaseGlobalTask', 'GlobalDailyTask', 'GlobalWeeklyTask', 'VerifyTasks')

    def functions_defined_in(self, module):
        """Yield every function the module itself defines, methods included, skipping ones it merely imported."""
        for value in vars(module).values():
            if isinstance(value, types.FunctionType) and value.__module__ == module.__name__:
                yield value
            elif isinstance(value, type) and value.__module__ == module.__name__:
                for attribute in vars(value).values():
                    if isinstance(attribute, types.FunctionType):
                        yield attribute

    def test_every_global_name_is_defined(self):
        for name in self.MODULES:
            module = importlib.import_module(f'src.global.{name}')
            for function in self.functions_defined_in(module):
                for instruction in dis.get_instructions(function):
                    if instruction.opname != 'LOAD_GLOBAL':
                        continue
                    used = instruction.argval
                    self.assertTrue(hasattr(module, used) or hasattr(builtins, used),
                                    f'{name}.{function.__qualname__} uses {used!r}, which that module neither defines nor imports')


class _Rail:
    """A stand-in for the daily task holding one fixed Wishlist rail, so the badge pairing can be checked without a game.

    Borrows the real method for the same reason `_CardScreen` does. `find_boxes` is the real matcher, and the frame is the 1080-high one the coordinates
    below were measured on.
    """

    flagged_categories = GlobalDailyTask.flagged_categories
    flagged_on_screen = GlobalDailyTask.flagged_on_screen
    height = 1080

    def __init__(self, boxes, foot=None):
        """Lay out the rail.

        Args:
            boxes: What OCR reads on the rail as it opens.
            foot: What it reads once an emulator's rail is scrolled to its foot. None stands for the PC client, which does not scroll.
        """
        self.boxes, self.foot, self.scrolled = boxes, foot, False
        self.box = types.SimpleNamespace(left=None)

    def ocr(self, *args, **kwargs):
        return self.foot if self.scrolled else self.boxes

    def is_adb(self):
        return self.foot is not None

    def swipe_relative(self, from_x, from_y, to_x, to_y, duration=0):
        self.scrolled = to_y < from_y

    def sleep(self, seconds):
        pass

    def rail_badge_lit(self, name):
        return False

    def find_boxes(self, boxes, match=None, boundary=None):
        return find_boxes_by_name(boxes, match) if match else boxes

    def log_info(self, message, notify=False):
        pass


class _Checkout:
    """A stand-in for the daily task sitting on one Wishlist category, fed one fixed read of what Purchase All left on screen.

    Borrows the real `purchase_category`, and counts presses of Back. The dialog's own button is only found when the read holds one.
    """

    purchase_category = GlobalDailyTask.purchase_category

    def __init__(self, after_purchase_all):
        self.after_purchase_all = after_purchase_all
        self.box = types.SimpleNamespace(bottom_right=None)
        self.backs = 0

    def wait_click_ocr(self, match=None, **kwargs):
        return bool(match.search('Purchase All') or find_boxes_by_name(self.after_purchase_all, match))

    def box_of_screen(self, *args):
        return None

    def ocr(self, *args, **kwargs):
        return self.after_purchase_all

    def find_boxes(self, boxes, match=None, boundary=None):
        return find_boxes_by_name(boxes, match)

    def back(self, after_sleep=0):
        self.backs += 1

    def wait_pop_up(self, **kwargs):
        pass

    def log_info(self, message, notify=False):
        pass


class TestWishlistBadges(unittest.TestCase):
    """The rail is read once and only the categories carrying a count are opened.

    Coordinates come from a real 1920x1080 Wishlist screenshot: names down the left at x~90-200, badges in their yellow squares at x~232, level with the
    middle of a name that wraps onto two lines. A badge missed here costs a purchase, so the pairing is worth pinning down.
    """

    def rail(self):
        """The real rail: Platoon, Dispatch and Battlelog hold something, the other three do not."""
        return [Box(88, 155, 110, 50, name='Furniture'), Box(88, 190, 60, 32, name='Shop'),
                Box(88, 262, 90, 32, name='Platoon'), Box(88, 296, 60, 32, name='Shop'), Box(226, 272, 20, 24, name='1'),
                Box(88, 366, 100, 32, name='Dispatch'), Box(88, 400, 60, 32, name='Shop'), Box(226, 376, 20, 24, name='9'),
                Box(88, 468, 105, 32, name='Battlelog'), Box(88, 502, 90, 32, name='Trading'), Box(226, 478, 20, 24, name='2'),
                Box(88, 572, 90, 32, name='Neural'), Box(88, 606, 120, 32, name='Integration'),
                Box(88, 674, 90, 32, name='Growth'), Box(88, 708, 60, 32, name='Stack')]

    def flagged(self, boxes):
        return [pattern.pattern for pattern in _Rail(boxes).flagged_categories()]

    def test_only_the_categories_with_a_badge_are_opened(self):
        self.assertEqual(['Platoon', 'Dispatch', 'Battlelog'], self.flagged(self.rail()))

    def test_a_badge_belongs_to_the_row_it_sits_on(self):
        """One badge must not flag a neighbour - the rows are only ~100px apart, so the tolerance has to stay under that."""
        one_badge = [box for box in self.rail() if not box.name.isdigit()]
        one_badge.append(Box(226, 376, 20, 24, name='9'))
        self.assertEqual(['Dispatch'], self.flagged(one_badge))

    def test_the_foot_of_an_emulator_rail_is_read_and_scrolled_back(self):
        """The rail is left at its top, since its foot hides the first category's name from the press that opens it."""
        task = _Rail(self.rail(), foot=[Box(103, 776, 130, 34, name='Growth'), Box(335, 800, 26, 25, name='4')])
        self.assertEqual(['Platoon', 'Dispatch', 'Battlelog', 'Growth'], [pattern.pattern for pattern in task.flagged_categories()])
        self.assertFalse(task.scrolled)


class TestWishlistButtons(unittest.TestCase):
    """The Wishlist is the one flow that spends, so what it is willing to press is worth pinning down."""

    def test_the_two_buy_buttons_never_match_each_other(self):
        """Both sit in the bottom right - Purchase All on the page, Purchase(s) in the dialog over it."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertTrue(daily.PURCHASE_ALL.search('Purchase All'))
        self.assertIsNone(daily.PURCHASE_ALL.search('Purchase(s)'), 'PURCHASE_ALL matches the dialog button')
        self.assertTrue(daily.PURCHASE_CONFIRM.search('Purchase(s)'))
        self.assertTrue(daily.PURCHASE_CONFIRM.search('Purchases'), 'OCR drops the brackets often enough to allow for it')
        self.assertIsNone(daily.PURCHASE_CONFIRM.search('Purchase All'), 'PURCHASE_CONFIRM matches the page button')

    def test_wishlist_buying_is_off_until_it_is_asked_for(self):
        """It is the only flow that spends anything, so a fresh install must not start buying on its own."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        keys = [key for key, method, _ in daily.FLOWS if method == 'buy_wishlist']
        self.assertEqual(['Buy Wishlist Items'], keys)
        self.assertIn('Buy Wishlist Items', daily.FLOWS_OFF_BY_DEFAULT)


class TestWishlistCheckout(unittest.TestCase):
    """What Purchase All leaves on screen decides whether the flow confirms, backs out, or simply moves on.

    Both reads are live ones from 2026-10-26 and 2026-08-24 at 1920x1080.
    """

    def short_of_currency(self):
        """Platoon Shop wanting 12000 against 6545 on hand. The game draws no dialog and leaves the Wishlist rows where they were."""
        return [Box(286, 165, 390, 40, name="Balthilde's Neural Archive ×1"), Box(943, 163, 130, 30, name='Number:5'),
                Box(347, 210, 130, 30, name='Weekly Limit 5'), Box(286, 335, 580, 40, name='Military Grade Base Component Random Box'),
                Box(286, 478, 410, 40, name='Apex Component Random Box')]

    def dialog(self):
        """The Purchase Details dialog that a category with enough currency opens."""
        return [Box(400, 260, 390, 40, name="Balthilde's Neural Archive ×1"), Box(943, 300, 130, 30, name='Number: 5'),
                Box(860, 180, 200, 36, name='Purchase Details'), Box(1100, 300, 80, 30, name='20311'),
                Box(1160, 815, 140, 36, name='Purchase(s)')]

    def test_no_dialog_means_nothing_to_back_out_of(self):
        """Pressing Back here left the Wishlist itself, so every category after Platoon went unbought on 2026-10-26."""
        task = _Checkout(self.short_of_currency())
        self.assertFalse(task.purchase_category('Platoon'))
        self.assertEqual(0, task.backs, 'Back pressed with no dialog open, which leaves the Wishlist')

    def test_an_open_dialog_is_confirmed(self):
        task = _Checkout(self.dialog())
        self.assertTrue(task.purchase_category('Platoon'))
        self.assertEqual(0, task.backs)

    def test_a_late_reward_popup_is_waited_for(self):
        """One that came 8 seconds after the purchase covered the rail, so the next category went unbought on 2027-01-01."""
        clock, shown = [0.0], [True]

        def wait_ocr(time_out=0, **kwargs):
            clock[0] += time_out
            return [Box(900, 940, 100, 30, name='Click anywhere to exit')] if shown[0] and clock[0] >= 8 else None

        task = _Checkout(self.dialog())
        task.box.bottom, task.wait_ocr = None, wait_ocr
        task.click = lambda *args, **kwargs: shown.__setitem__(0, False)
        task.wait_pop_up = types.MethodType(GlobalDailyTask.wait_pop_up, task)
        with mock.patch('time.time', lambda: clock[0]):
            self.assertTrue(task.purchase_category('Battlelog'))
        self.assertFalse(shown[0])


class TestFlowOrder(unittest.TestCase):
    """`FLOWS` is the run order, so where a flow sits in it is behaviour rather than presentation."""

    def order(self):
        """Read the flow keys in the order the daily task runs them.

        Returns:
            The config keys from `FLOWS`, in table order.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        return [key for key, _, _ in daily.FLOWS]

    def test_the_crew_deck_runs_before_anything_that_fights(self):
        """The food and drink buffs only apply to battles fought after they are picked up, so a Crew Deck that runs later spends the day's buffs on nothing."""
        order = self.order()
        crew = order.index('Crew Deck')
        for key in ('Start Loop', 'Run Event Supply'):
            self.assertLess(crew, order.index(key), f'{key!r} fights, so the Crew Deck buffs have to be collected first')


# A flow table naming methods on `_Flows` rather than real ones, so the runner can be exercised without any of the navigation the real flows do.
ISOLATION_FLOWS = (
    ('One', 'one', ''),
    ('Two', 'two', ''),
    ('Three', 'three', ''),
)


class _Flows(_OnPC):
    """A stand-in task for `run_flows`, scripted with which flows raise, which park, and which toggles are off."""

    leave_parked_screen = BaseGlobalTask.leave_parked_screen
    run_flow = BaseGlobalTask.run_flow
    stop_flow = BaseGlobalTask.stop_flow
    keep_flow_line = BaseGlobalTask.keep_flow_line
    flow_lines = None
    flow_ended_early = False

    def __init__(self, raises=None, off=(), at_home=False, parks=(), homes=(), stops=None, notes=None):
        """Build the stand-in.

        Args:
            raises: Config key to the exception that flow should raise.
            off: Config keys whose toggles are switched off.
            at_home: Whether the home screen is showing when a flow raises.
            parks: Config keys whose flow stops early on a screen it means to leave up for the flow behind it.
            homes: Config keys whose flow ends by going home, as every ordinary ending does.
            stops: Config key to the `stop_flow` reasons that flow gives, in order.
            notes: Config key to the notify lines that flow logs, in order.
        """
        self.raises = raises or {}
        self.stops = stops or {}
        self.notes = notes or {}
        self.info = {}
        self.config = {key: key not in off for key, _, _ in ISOLATION_FLOWS}
        self.at_home = at_home
        self.parks = parks
        self.homes = homes
        self.parked = False
        self.ran = []
        self.logged = []
        self.errors = []
        self.recovered = 0

    def one(self):
        self.flow_ran('One')

    def two(self):
        self.flow_ran('Two')

    def three(self):
        self.flow_ran('Three')

    def flow_ran(self, key):
        """Record that a flow ran, and raise on its behalf if it was scripted to.

        Args:
            key: The flow's config key.

        Raises:
            Exception: Whatever `raises` holds for this flow.
        """
        self.ran.append(key)
        for note in self.notes.get(key, ()):
            self.log_info(note, notify=True)
        for reason in self.stops.get(key, ()):
            self.stop_flow(reason)
        if key in self.homes:
            self.go_home()
        if key in self.parks:
            self.parked = True
        if key in self.raises:
            raise self.raises[key]

    def ensure_main(self, recheck_time=1, time_out=30):
        pass

    def is_main(self, esc=True):
        return self.at_home

    def go_home(self):
        self.recovered += 1
        self.parked = False

    def dump_screen(self, label):
        pass

    def info_set(self, key, value):
        self.info[key] = value

    def log_info(self, message, notify=False):
        self.logged.append(message)
        if notify:
            self.keep_flow_line(message)

    def log_error(self, message, exception=None, notify=False):
        self.errors.append(message)


class TestSharedSettings(unittest.TestCase):
    """A single-flow task's settings are Global Daily's own, so changing one in either place changes both."""

    def shared(self):
        """Build the window a single-flow task gets onto a stand-in for Global Daily's config.

        Returns:
            The stand-in config and the window onto it.
        """
        verify = importlib.import_module('src.global.VerifyTasks')
        daily = {'Event Banner Slots': '4', 'Buy Wishlist Items': True}
        return daily, verify.SharedSettings(lambda: daily, {'Event Banner Slots': '1'})

    def test_one_value_is_saved_for_both(self):
        daily, settings = self.shared()
        self.assertEqual('4', settings['Event Banner Slots'])
        settings['Event Banner Slots'] = '1,2'
        self.assertEqual('1,2', daily['Event Banner Slots'])
        settings.reset_to_default()
        self.assertEqual({'Event Banner Slots': '1', 'Buy Wishlist Items': True}, daily)


class TestFlowRows(unittest.TestCase):
    """The Info tab gets one row per flow, so a finished run says which flows did what without reading the log."""

    def run_flows(self, task):
        """Run `ISOLATION_FLOWS` against a stand-in task.

        Args:
            task: The `_Flows` stand-in to run.
        """
        BaseGlobalTask.run_flows(task, ISOLATION_FLOWS, 'Test run')

    def test_every_flow_gets_a_row_in_table_order(self):
        task = _Flows()
        self.run_flows(task)
        self.assertEqual(['Log', 'Summary', 'One', 'Two', 'Three'], list(task.info))

    def test_a_flow_that_raises_reads_failed_with_the_error(self):
        task = _Flows(raises={'Two': Exception('boom')})
        self.run_flows(task)
        self.assertTrue(task.info['Two'].startswith('Failed in '), task.info['Two'])
        self.assertIn('Boom.', task.info['Two'])

    def test_a_stop_request_marks_the_running_flow_stopped(self):
        """Pressing Stop ends the run, and the flow it interrupted should not be left reading Running forever."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        task = _Flows(raises={'One': base.STOP_THE_RUN[0]('stopped')})
        with self.assertRaises(base.STOP_THE_RUN[0]):
            self.run_flows(task)
        self.assertTrue(task.info['One'].startswith('Stopped in '), task.info['One'])
        self.assertEqual('Waiting', task.info['Two'])


class TestElapsedRow(unittest.TestCase):
    """The header's live clock goes when the run stops, so the run leaves its time as the top Info row."""

    def bare(self, enabled=True, started=0.0):
        """Build a `BaseGlobalTask` without its framework setup.

        Args:
            enabled: Whether the task is still enabled when `disable` is called.
            started: The run's `start_time`, 0 for a task that never started.

        Returns:
            The bare task, holding one Log row.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        task = object.__new__(base.BaseGlobalTask)
        task._enabled = enabled
        task.start_time = started
        task.info = {'Log': 'Global Daily complete.'}
        return task

    def test_a_run_that_ends_puts_its_time_first(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        task = self.bare(started=time.time() - 65)
        with mock.patch.object(BaseTask, 'disable') as framework:
            task.disable()
        framework.assert_called_once()
        self.assertEqual(['Time Elapsed', 'Log'], list(task.info))
        self.assertIn(task.info['Time Elapsed'], (base.clock(65), base.clock(66)))


class _Detail:
    """A stand-in for the framework's `TaskDetail`: an Info table built the way the framework builds it, and a `_fill_info` that writes `rows` into it."""

    def __init__(self):
        self.rows = []
        self.info_table = QTableWidget(0, 2)
        self.info_table.verticalHeader().setDefaultSectionSize(40)
        self.info_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.info_table.horizontalHeader().setStretchLastSection(True)
        self.info_table.resize(600, 400)

    def _fill_info(self):
        self.info_table.setRowCount(len(self.rows))
        for row, (key, value) in enumerate(self.rows):
            self.info_table.setItem(row, 0, QTableWidgetItem(key))
            self.info_table.setItem(row, 1, QTableWidgetItem(value))

    def _has_info(self):
        return bool(self.rows)


class TestInfoTable(unittest.TestCase):
    """The flow rows carry a sentence or three, and the framework fixes every row at one height."""

    @classmethod
    def setUpClass(cls):
        # Widgets need an application. Run alone, nothing else in this module has made one yet.
        cls.app = QApplication.instance() or QApplication([])

    def patched(self):
        """Build a fresh stand-in class and patch it.

        Returns:
            The patched class.
        """
        info_table = importlib.import_module('src.info_table')
        detail = type('Detail', (_Detail,), {})
        info_table.patch(detail)
        return detail

    def test_a_wrapped_row_grows_and_a_short_one_keeps_the_framework_height(self):
        detail = self.patched()()
        detail.rows = [('Log', 'Global Daily complete.'), ('Crew Deck', 'Done in 03:05. ' + 'Tea Time: already done today, skipping it. ' * 6)]
        detail._fill_info()
        self.assertEqual(40, detail.info_table.rowHeight(0))
        self.assertGreater(detail.info_table.rowHeight(1), 40)


class TestFlowIsolation(unittest.TestCase):
    """A flow that raises should cost its own flow, not every flow behind it.

    The daily runs its flows back to back off one table, and with no handling around them the first raise ended the run where it stood.
    """

    def run_flows(self, task):
        """Run `ISOLATION_FLOWS` against a stand-in task.

        Args:
            task: The `_Flows` stand-in to run.
        """
        BaseGlobalTask.run_flows(task, ISOLATION_FLOWS, 'Test run')

    def test_a_flow_that_raises_does_not_take_the_rest_of_the_run_with_it(self):
        task = _Flows(raises={'One': Exception('could not reach the home screen')})
        self.run_flows(task)
        self.assertEqual(['One', 'Two', 'Three'], task.ran)

    def test_the_screen_is_recovered_before_the_next_flow(self):
        """The failed flow left the screen wherever it stopped, and the next one starts from the home screen."""
        task = _Flows(raises={'One': Exception('could not reach the home screen')})
        self.run_flows(task)
        self.assertEqual(1, task.recovered)

    def test_the_finish_message_names_the_flows_that_stopped_early(self):
        """A run that says it is complete when two of its flows never happened is the report that hid this in the first place."""
        task = _Flows(raises={'One': Exception('boom'), 'Three': Exception('boom')})
        self.run_flows(task)
        self.assertIn('One', task.logged[-1])
        self.assertIn('Three', task.logged[-1])
        self.assertNotIn('Two', task.logged[-1])

    def test_a_run_whose_last_flow_parked_is_brought_home(self):
        """A flow may park on a shared screen so the next one can start from it, and the last flow has no next one to hand it to."""
        task = _Flows(parks=('Three',))
        self.run_flows(task)
        self.assertEqual(1, task.recovered, 'a run that ends on a parked screen should still finish at home')

    def test_a_stop_request_still_ends_the_run(self):
        """Stopping the task, the app quitting, and losing the game window are all reasons there is no next flow to move on to.

        Read off `STOP_THE_RUN` rather than restated, so anything added to it is covered here without the list having to be kept in step by hand.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        self.assertTrue(base.STOP_THE_RUN, 'nothing is being let through to the executor')
        for error_class in base.STOP_THE_RUN:
            task = _Flows(raises={'One': error_class('the run is over')})
            with self.assertRaises(error_class, msg=f'{error_class.__name__} should end the run rather than being stepped over'):
                self.run_flows(task)
            self.assertEqual(['One'], task.ran)


class TestStopFlow(unittest.TestCase):
    """The two endings a flow has short of finishing - something was not found, and there was nothing to do - want the same three steps.

    Where the screen is left is the part that differs: an exit that read the game correctly can leave it on a screen the next flow wants.
    """

    def test_it_says_why_and_goes_home(self):
        stopping = _Flows()
        self.assertFalse(stopping.stop_flow('Nothing to collect.'))
        self.assertEqual(['Nothing to collect.'], stopping.logged)
        self.assertEqual(1, stopping.recovered)

    def test_a_parked_exit_leaves_the_screen_where_it_is(self):
        """Only safe where every flow behind it can start from that screen, which is why it is asked for rather than assumed."""
        stopping = _Flows()
        self.assertFalse(stopping.stop_flow('Nothing to collect.', home=False))
        self.assertEqual(0, stopping.recovered)
        self.assertTrue(stopping.parked, 'the run has to know it was left there, so it can put it back at the end')


class _PeakValue:
    """A stand-in for the weekly task, scripted with whether the popup opens itself.

    Borrows the real method for the same reason `_CardScreen` does - it only looks for one label and clicks one button.
    """

    def __init__(self, opens_itself, has_button=True):
        self.opens_itself = opens_itself
        self.has_button = has_button
        self.open = opens_itself
        self.button_presses = 0
        self.logged = []
        self.box = types.SimpleNamespace(bottom_right=None, bottom_left=None)

    def open_periodic_returns(self):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        return weekly.GlobalWeeklyTask.open_periodic_returns(self)

    def wait_ocr(self, match=None, box=None, time_out=0, **kwargs):
        return [Box(1416, 837, 190, 60, name='Claim All')] if self.open else []

    def wait_click_ocr(self, match=None, box=None, time_out=0, **kwargs):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        if match is not weekly.PERIODIC_RETURNS or not self.has_button:
            return None
        self.button_presses += 1
        self.open = True
        return Box(204, 1013, 280, 60, name='Periodic')

    def log_info(self, message, notify=False):
        self.logged.append(message)


class TestPeakValueRewards(unittest.TestCase):
    """Selecting the mode in the rail only brings up its card - the rewards are two screens further in.

    The flow used to look for a Claim All on the card itself, find none, and report that there was nothing to claim, which is not the same thing as never
    having gone to look. Coordinates come from a real 1920x1080 capture of the card and of the Periodic Returns popup.
    """

    def test_the_reward_tally_is_not_read_off_the_reset_timer(self):
        """The card carries `Rewards Reset In 6 days 11 hours` in its corner, which an unanchored pattern matches just as readily as the tally's heading."""
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        self.assertTrue(weekly.REWARDS.search('Rewards'))
        for heading in ('Rewards Reset In 6 days 11 hours', 'Rewards Reset', 'Reward Progress'):
            self.assertIsNone(weekly.REWARDS.search(heading), f'REWARDS matches {heading!r}, which is not the tally')

    def test_a_popup_that_stays_shut_is_opened_from_the_button(self):
        """Once the weekly auto-open has been used and dismissed it does not happen again, so the rewards are only reachable this way."""
        screen = _PeakValue(opens_itself=False)
        self.assertTrue(screen.open_periodic_returns())
        self.assertEqual(1, screen.button_presses)


class _WeeklyFlow:
    """Shared stand-in for the weekly flows, recording each step and where the flow left the screen.

    Both flows have the same shape - reach the mode from the rail, read a tally off its card, and either stop there or go in - so a subclass supplies only
    the tally it reads and what it does once it is in. Coordinates come from a real 1920x1080 capture of the rail and its card.
    """

    def __init__(self):
        self.actions = []
        self.logged = []
        self.dumped = []
        self.stopped = None
        self.parked = None
        self.went_home = False
        self.has_card_button = True
        self.box = types.SimpleNamespace(left=None, bottom_right=None)

    def info_set(self, key, value):
        pass

    def tally(self, label, value):
        pass

    def open_commission_mode(self, match):
        self.actions.append('mode')
        return True

    def ocr(self, **kwargs):
        return []

    def click_card_button(self, title, button, **kwargs):
        if not self.has_card_button:
            return None
        self.actions.append('proceed')
        return Box(1600, 362, 250, 45, name='Proceed')

    def go_home(self):
        self.went_home = True

    def log_info(self, message, notify=False):
        self.logged.append(message)

    def dump_screen(self, label):
        self.dumped.append(label)

    def stop_flow(self, message, dump=None, home=True):
        self.stopped = message
        self.parked = not home
        if dump:
            self.dumped.append(dump)
        return False


class _PeakValueFlow(_WeeklyFlow):
    """Scripted with what the reward tally reads.

    Separate from `_PeakValue`, which covers the Periodic Returns popup on its own. This one borrows `claim_peak_value` to check where the flow ends up.
    """

    def __init__(self, rewards=(0, 35)):
        super().__init__()
        self.rewards = rewards

    def claim_peak_value(self):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        return weekly.GlobalWeeklyTask.claim_peak_value(self)

    def read_counter_under(self, label, boxes=None, **kwargs):
        return self.rewards

    def open_periodic_returns(self):
        self.actions.append('returns')
        return True

    def wait_click_ocr(self, match=None, box=None, **kwargs):
        self.actions.append('claim all')
        return Box(1416, 837, 190, 60, name='Claim All')

    def wait_pop_up(self, time_out=15, count=100):
        pass

    def back(self, after_sleep=0):
        self.actions.append('close popup')


class TestPeakValueFlow(unittest.TestCase):
    """Where the flow leaves the screen, as opposed to how it reaches the rewards."""

    def test_rewards_waiting_are_claimed_and_the_run_goes_home(self):
        screen = _PeakValueFlow(rewards=(0, 35))
        screen.claim_peak_value()
        self.assertEqual(['mode', 'proceed', 'returns', 'claim all', 'close popup'], screen.actions)
        self.assertTrue(screen.went_home)


_MAX_BATTLES = importlib.import_module('src.global.BaseGlobalTask').MAX_BATTLES


class _BossFight(_WeeklyFlow):
    """Scripted with the attempts tally, whether the card carries its button, and whether Auto Mode runs.

    The Auto Mode dialog is a shared helper with tests of its own below, so it is scripted here as a single outcome rather than replayed press by press.
    """

    def __init__(self, attempts=(0, 3), has_card_button=True, battles=True):
        super().__init__()
        self.attempts = attempts
        self.has_card_button = has_card_button
        self.battles = battles

    def boss_fight(self):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        return weekly.GlobalWeeklyTask.boss_fight(self)

    def read_counter_under(self, label, boxes=None, **kwargs):
        return self.attempts

    def run_auto_battles(self, time_out):
        self.actions.append(('auto battles', time_out))
        return self.battles


class TestBossFight(unittest.TestCase):
    """Boss Fight spends its attempts through Auto Mode, so nothing here fights anything by hand."""

    def test_attempts_already_spent_stops_before_opening_the_mode(self):
        """`Attempts: 3/3` means the week is done, and going in anyway would spend nothing but time."""
        screen = _BossFight(attempts=(3, 3))
        self.assertFalse(screen.boss_fight())
        self.assertNotIn('proceed', screen.actions)
        self.assertIn('3/3', screen.stopped)

    def test_attempts_remaining_hand_over_to_auto_mode(self):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        screen = _BossFight(attempts=(0, 3))
        screen.boss_fight()
        self.assertEqual(['mode', 'proceed', ('auto battles', weekly.BOSS_BATTLE_TIME_OUT)], screen.actions)
        self.assertTrue(screen.went_home)


class _AutoBattles(_OnPC):
    """A stand-in for the base task, scripted with how far the Auto Mode dialog gets."""

    def __init__(self, has_auto=True, has_dialog=True, has_confirm=True, battles_end=True):
        self.has_auto = has_auto
        self.has_dialog = has_dialog
        self.has_confirm = has_confirm
        self.battles_end = battles_end
        self.actions = []
        self.logged = []
        self.poll_time_out = None
        self.pop_up_time_out = None
        self.box = types.SimpleNamespace(bottom_right=None, center=None)

    def box_of_screen(self, *args):
        return None

    def run_auto_battles(self, time_out):
        base = importlib.import_module('src.global.BaseGlobalTask')
        return base.BaseGlobalTask.run_auto_battles(self, time_out)

    def wait_click_ocr(self, match=None, box=None, **kwargs):
        base = importlib.import_module('src.global.BaseGlobalTask')
        if match is base.AUTO:
            if not self.has_auto:
                return None
            self.actions.append('auto')
            return Box(1283, 975, 185, 55, name='Auto')
        if match is base.CONFIRM:
            if not self.has_confirm:
                return None
            self.actions.append('confirm')
            return Box(991, 743, 350, 60, name='Confirm')
        return None

    def wait_ocr(self, match=None, box=None, **kwargs):
        if not self.has_dialog:
            return []
        self.actions.append('dialog')
        return [Box(813, 500, 300, 40, name='Number of Auto Battles: 1')]

    def click_relative(self, x, y, **kwargs):
        self.actions.append(('max', x, y))

    def poll_ocr(self, match, time_out=0, interval=0, **kwargs):
        self.actions.append('poll')
        self.poll_time_out = time_out
        return [Box(0, 0, 10, 10, name='Items Obtained')] if self.battles_end else []

    def wait_pop_up(self, time_out=0, count=0, **kwargs):
        self.actions.append('overlays')
        self.pop_up_time_out = time_out
        return True

    def log_info(self, message, notify=False):
        self.logged.append(message)


class TestAutoBattles(unittest.TestCase):
    """The Auto Mode dialog, shared by the event Supply stages and Boss Fight."""

    def test_the_auto_button_is_not_matched_by_the_dialog_it_opens(self):
        """Pressing Auto puts `Auto Mode Preparation` on screen, which an unanchored pattern matches just as readily as the button."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        self.assertTrue(base.AUTO.search('Auto'))
        for other in ('Auto Mode Preparation', 'Auto Battle', 'Number of Auto Battles: 1'):
            self.assertIsNone(base.AUTO.search(other), f'AUTO matches {other!r}, which is not the button')

    def test_the_dialog_is_filled_in_before_it_is_confirmed(self):
        """Confirming first would spend one attempt where the caller asked for all of them."""
        screen = _AutoBattles()
        self.assertTrue(screen.run_auto_battles(300))
        self.assertEqual(['auto', 'dialog', ('max',) + _MAX_BATTLES, 'confirm', 'poll', 'overlays'], screen.actions)

    def test_each_missing_control_gives_up_rather_than_pressing_on(self):
        """The max-attempts control is clicked by position, so carrying on without the dialog would click whatever is underneath those coordinates."""
        for kwargs, missing in ((dict(has_auto=False), 'auto'), (dict(has_dialog=False), 'dialog'), (dict(has_confirm=False), 'confirm')):
            with self.subTest(**kwargs):
                screen = _AutoBattles(**kwargs)
                self.assertFalse(screen.run_auto_battles(300))
                self.assertNotIn(missing, screen.actions)
                self.assertNotIn('poll', screen.actions)


class TestGlobalFlowWiring(unittest.TestCase):
    """Static checks on the flow tables. No game, no OCR - these guard the wiring only."""

    def test_every_flow_names_a_real_method(self):
        """A typo in a FLOWS method name would only surface when that flow ran, so check it here."""
        for module_name, class_name in (('GlobalDailyTask', 'GlobalDailyTask'), ('GlobalWeeklyTask', 'GlobalWeeklyTask')):
            module = importlib.import_module(f'src.global.{module_name}')
            task_class = getattr(module, class_name)
            for key, method, description in module.FLOWS:
                self.assertTrue(hasattr(task_class, method), f'{class_name}.{method} is missing, referenced by {key!r}')
                self.assertTrue(description.strip(), f'{key!r} has no settings description')

    def test_single_flow_tasks_cover_every_flow(self):
        """Every composed flow should be individually runnable, so a new flow is not left unverifiable."""
        verify = importlib.import_module('src.global.VerifyTasks')
        daily = importlib.import_module('src.global.GlobalDailyTask')
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')

        wrapped = {task_class.flow for task_class in vars(verify).values()
                   if isinstance(task_class, type) and getattr(task_class, 'flow', None)}
        for _, method, _ in daily.FLOWS + weekly.FLOWS:
            self.assertIn(method, wrapped, f'{method} has no single-flow task in VerifyTasks')


if __name__ == '__main__':
    unittest.main()
