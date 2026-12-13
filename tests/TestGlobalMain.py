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
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPalette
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


def opaque_colours(pixmap):
    """The fully opaque colours in a drawn icon.

    Args:
        pixmap: The drawn icon.

    Returns:
        A set of lowercase `#rrggbb` names.
    """
    image = pixmap.toImage()
    pixels = (image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height()))
    return {pixel.name() for pixel in pixels if pixel.alpha() == 255}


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

    def test_the_flower_screen_alone_is_not_covered(self):
        """A press the game swallowed leaves this screen up, and it must not read as the press having worked."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/water_flower_screen_unpressed.jpg')
        self.assertTrue(self.task.ocr(box=self.task.box_of_screen(*daily.WATER_BUTTON_BAND), match=daily.WATER))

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

        Both frames are the Iliad page with only Part 1 open. The release run pressed the locked card three times and gave up.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.set_image('tests/images/event_parts_supply_100.jpg')
        entry = self.task.supply_entry()
        self.assertIsNotNone(entry)
        self.assertLess(entry.x, self.task.width / 2, f'should open Part 1, got {entry.name!r} at {entry.x}')
        self.assertFalse(daily.SUPPLY.search(entry.name), f'should open a card, not press {entry.name!r} as the Supply button')
        # Part 1 has nothing cleared here, so there is nothing to open at all, and least of all the locked card.
        self.set_image('tests/images/event_parts_locked_part_right.jpg')
        self.assertIsNone(self.task.supply_entry())

    def test_a_split_read_of_a_locked_card_is_not_taken_for_the_supply_button(self):
        """OCR can break a card's line apart. A bare "Supply" on a page of part cards still belongs to its card, locked or not."""
        boxes = [
            Box(112, 967, 148, 28, name='Iliad -Part 1'), Box(112, 999, 216, 31, name='Story 0% Supply 40%'),
            Box(1705, 820, 132, 38, name='Not enabled'), Box(1666, 862, 170, 27, name='lliad - Part 1.5'),
            Box(1620, 891, 90, 34, name='Story 0%'), Box(1730, 891, 70, 34, name='Supply'),
            Box(1687, 939, 142, 40, name='Not enabled'), Box(1670, 979, 148, 28, name='Iliad-Part2'), Box(1717, 1002, 98, 41, name='Story0%'),
        ]
        self.set_image('tests/images/event_parts_locked_part_right.jpg')
        with mock.patch.object(self.task, 'ocr', return_value=boxes):
            entry = self.task.supply_entry()
        self.assertEqual(112, entry.x)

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

    def test_a_caller_can_still_press_without_waiting(self):
        """A button on a screen that is already still has nothing to wait for, and the caller is what knows that."""
        found = [Box(1694, 1007, 190, 60, name='Claim All')]
        done, _ = self.press(self.task.wait_click_ocr, found, match=re.compile('Claim All'), pause=0)
        self.assertEqual([('sleep', 0), ('press',)], done)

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

    def test_a_button_that_never_appears_is_not_pressed(self):
        done, _ = self.press(self.task.wait_click_ocr, None, match=re.compile('Claim All'))
        self.assertEqual([], done)

    def test_the_nav_bar_press_waits_the_same_beat(self):
        """`click_ocr_word` aims at a word inside a merged box, but it is still a press onto a page that may still be animating in."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        found = [Box(1341, 1007, 220, 60, name='Voyage Formation')]
        done, looked = self.press(self.task.click_ocr_word, found, match=re.compile('Formation'))
        self.assertEqual([('sleep', base.BUTTON_PAUSE), ('press',)], done)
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

    def test_a_checked_topic_is_passed_over_even_when_read_first(self):
        """Read order is left to OCR, so the checked topic is put first to show it is the check that decides, not the position."""
        topics = self.topics_on('tea_time_topics_one_picked')
        offered = [topics['About Leadership'], topics['About Bikes']]
        with (
            mock.patch.object(self.task, 'wait_ocr', return_value=offered),
            mock.patch.object(self.task, 'sleep'),
            mock.patch.object(self.task, 'click') as clicked,
        ):
            self.assertTrue(self.task.pick_new_topic('Tea Time'))
        self.assertEqual('About Bikes', clicked.call_args.args[0].name)

    def test_a_scene_whose_topics_are_all_picked_clicks_none(self):
        """It still answers that the choice was seen, so the scene stops spending a look on it before every Skip."""
        topics = self.topics_on('tea_time_topics_one_picked')
        with mock.patch.object(self.task, 'wait_ocr', return_value=[topics['About Leadership']]), mock.patch.object(self.task, 'click') as clicked:
            self.assertTrue(self.task.pick_new_topic('Tea Time'))
        clicked.assert_not_called()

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

    def test_single_flow_tasks_sit_on_the_flow_checks_page_named_after_their_toggle(self):
        """Named as the Daily and Weekly settings name the same flow, so one flow never goes by two names."""
        region = importlib.import_module('src.region')
        tasks = self.built_tasks()
        for class_name in [name for _, name in region.GLOBAL_TASKS if name.startswith('Run')]:
            task = tasks[class_name]
            with self.subTest(class_name):
                self.assertEqual(region.CHECKS_GROUP, task.group_name)
                self.assertNotIn('Run: ', task.name)
                self.assertTrue(task.description, f'{class_name} has no description')
                self.assertIsNone(task.instructions, f"{class_name} would show Global Daily's first-run checklist")
        self.assertEqual('Run Event Supply', tasks['RunEventSupply'].name)
        self.assertEqual('Claim Peak Value Rewards', tasks['RunPeakValue'].name)

    def test_go_home_is_hidden_but_still_registered(self):
        """Removing it would shift every later `-t N`, and the MCP remote control still starts it by class name."""
        self.assertFalse(self.built_tasks()['RunGoHome'].visible)

    def test_diagnosis_moves_to_the_flow_checks_page(self):
        region = importlib.import_module('src.region')
        diagnosis = self.built_tasks()['DiagnosisTask']
        self.assertEqual(region.CHECKS_GROUP, diagnosis.group_name)
        self.assertEqual(region.DIAGNOSIS_TEXT, diagnosis.description)

    def tasks_page(self, saved_filter='all'):
        """The real Tasks page over the real tasks, with `saved_filter` as the tab remembered from last time and nothing touching `configs/`.

        Args:
            saved_filter: The tab key the page should find saved.

        Returns:
            The built `TasksPage`.
        """
        tasks_page = importlib.import_module('ok.ui.qt.tasks.tasks_page')
        with mock.patch.object(tasks_page, 'Config', lambda *_: {'filter': saved_filter}):
            page = tasks_page.TasksPage()
        self.addCleanup(page.deleteLater)
        return page

    def test_tasks_page_opens_on_global_checks_whatever_was_open_last(self):
        """Global Daily and Weekly are what the app is opened for, so a tab left open last time should not hide them."""
        region = importlib.import_module('src.region')
        for saved in ('all', 'group:Flow Checks'):
            with self.subTest(saved):
                page = self.tasks_page(saved)
                self.assertEqual(f'group:{region.GLOBAL_CHECKS_GROUP}', page.current_filter())
                self.assertEqual(['Global Daily', 'Global Weekly', 'Clear Event Story'], [row.task.name for row in page.onetime_section.rows if not row.isHidden()])
                self.assertEqual('Global Daily', page.selected_task.name)

    def test_tasks_page_lists_global_checks_before_flow_checks(self):
        """Diagnosis registers first, so left alone the tab of tasks run while fixing something would come first."""
        region = importlib.import_module('src.region')
        self.assertEqual(['all', f'group:{region.GLOBAL_CHECKS_GROUP}', f'group:{region.CHECKS_GROUP}'], self.tasks_page().filter_tabs.keys())

    def test_tab_picked_this_session_survives_a_task_list_refresh(self):
        """Opening on Global Checks is for a fresh start only. The page rebuilds its tabs whenever the task list changes."""
        page = self.tasks_page()
        page.set_filter('all')
        page.refresh_tasks()
        self.assertEqual('all', page.current_filter())

    def test_every_visible_task_has_its_own_icon(self):
        """Without one a row falls back to a two-letter monogram."""
        drawn = {}
        for name, task in self.built_tasks().items():
            if task.visible:
                with self.subTest(name):
                    self.assertIsInstance(task.icon, QIcon)
                    drawn[bytes(task.icon.pixmap(QSize(32, 32)).toImage().constBits())] = name
        self.assertEqual(12, len(drawn), f'two tasks share an icon: {drawn.values()}')

    def test_task_icons_draw_their_key_colour_and_the_themes_ink_in_both_themes(self):
        """The whole reason for the custom engine: the framework's own tint would flatten these to one colour."""
        task_icons = importlib.import_module('src.task_icons')
        self.addCleanup(theme.set_theme, theme.mode)
        for key in (task_icons.ORANGE, task_icons.TEAL):
            icon = task_icons.two_tone('daily', key)
            for mode in (Theme.DARK, Theme.LIGHT):
                with self.subTest(mode=mode, key=key):
                    theme.set_theme(mode)
                    colours = opaque_colours(icon.pixmap(QSize(64, 64)))
                    self.assertIn(key[theme.is_dark()].lower(), colours)
                    self.assertIn(theme.color('text').name(), colours)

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

    def test_global_checks_holds_the_composed_runs_and_the_event_story(self):
        region = importlib.import_module('src.region')
        grouped = [name for name, task in self.built_tasks().items() if task.group_name == region.GLOBAL_CHECKS_GROUP]
        self.assertEqual(['GlobalDailyTask', 'GlobalWeeklyTask', 'GlobalStoryTask'], grouped)

    def test_global_daily_offers_the_first_run_checklist(self):
        self.assertIn('docs/en/global-tasks.md', self.task.instructions)


class TestMenuLabelFilter(unittest.TestCase):
    """Guards the home-screen check against text that merely mentions the menu entries.

    Every string here came out of a real run's OCR, not from imagination.
    """

    def test_real_menu_entries_are_kept(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        for name in ('Campaign', 'Refitting', 'Room', 'Refitting Room', 'Crew Deck', 'Recruitment', 'Shop', 'Public Area'):
            self.assertTrue(base.is_menu_label(name), f'{name!r} is a real home-screen entry and must count')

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

    def test_the_old_corner_missed_the_quality_selection_pages(self):
        """The regression itself, written down so the reason for the wider region survives."""
        x0, y0 = 0.5 * 1920, 0.5 * 1080
        for name, px, py in (('Weekly Joy Supply Box', 461, 848), ('Daily Supply Box in Regular Gift Pack', 461, 493)):
            self.assertFalse(x0 <= px and y0 <= py, f'{name} was already reachable, so the wider grid would be pointless')

    def test_the_category_and_tabs_are_told_apart(self):
        """All three are clicked by one distinctive word, so any overlap would navigate somewhere unintended."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        treasured, regular = daily.FREE_BOX_TABS
        self.assertTrue(treasured.search('Treasured Gift Pack'))
        self.assertTrue(regular.search('Regular Gift Pack'))
        self.assertTrue(regular.search('Regul'), 'OCR has cut the tab label short to this on a live shop read')
        self.assertTrue(daily.QUALITY_SELECTION.search('Quality'), 'the label wraps, so the first word alone has to match')
        for label in ('Treasured Gift Pack', 'Beginner Package', 'Standard Package', 'Quality Selection'):
            self.assertIsNone(regular.search(label), f'the Regular tab pattern also matches {label!r}')
        for label in ('Regular Gift Pack', 'Beginner Package', 'Standard Package'):
            self.assertIsNone(treasured.search(label), f'the Treasured tab pattern also matches {label!r}')
        for label in ('Premium Selections', 'Outfit Boutique', 'Custom Skin', 'Trading Post'):
            self.assertIsNone(daily.QUALITY_SELECTION.search(label), f'the category pattern also matches {label!r}')

    def test_free_stays_anchored_to_the_whole_label(self):
        """The wider grid takes in prices and Locked badges that the old corner never saw."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertTrue(daily.FREE.search('Free'))
        for other in ('$ 4.99', 'Locked', 'Freebie', 'Free Trial'):
            self.assertIsNone(daily.FREE.search(other), f'FREE matches {other!r}, which is not a claimable box')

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

    def test_a_short_setting_pads_with_taps(self):
        """A setting naming fewer durations than the walk has keys shortens the walk rather than raising."""
        self.assertEqual([1.0, 0.0], self.walk_times('1.0', 2))

    def test_the_kitchen_walk_ends_on_a_tap_right(self):
        """Holding back alone stops just short of the kitchen. One tap right brings Delicious Cuisine into reach."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        station = next(station for station in daily.STATIONS if station.label == 'Delicious Cuisine')
        self.assertEqual(['s', 'd'], station.keys)

    def test_every_walk_default_fits_the_single_line_editor(self):
        """The settings panel picks its editor by how long the value is: 16 characters or fewer gets a one-line box, anything longer a multi-line one.

        A walk timing is one short line and reads as a mistake in a box five times its height, so the defaults are written to two decimals. That is 10ms of
        precision on a key held for whole seconds, which is finer than the walk can be measured by hand anyway.
        """
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for key, default, _ in daily.WALK_OPTIONS:
            self.assertLessEqual(len(default), 16, f'{key} default {default!r} is {len(default)} characters and gets the tall editor')

    def test_a_non_numeric_setting_is_rejected(self):
        """Callers catch this to skip the station rather than crash the whole run."""
        with self.assertRaises(ValueError):
            self.walk_times('fast', 2)


class TestReverseWalk(unittest.TestCase):
    """Stations are chained inside one visit now, so the character walks back to the entrance rather than leaving and coming in again.

    Every walk is timed from the entrance, so the way back is the way out played backwards - the keys in the opposite order, each swapped for the one that
    undoes it, and the durations reversed to match.
    """

    def reverse_walk(self, keys, times):
        return importlib.import_module('src.global.GlobalDailyTask').reverse_walk(keys, times)

    def test_the_way_back_is_the_way_out_backwards(self):
        """Tea Time walks left-forward-right. The last leg is undone first, so coming home is left-back-right with the durations in the opposite order."""
        self.assertEqual((['a', 's', 'd'], [0.495, 1.25, 0.636]), self.reverse_walk(['a', 'w', 'd'], [0.636, 1.25, 0.495]))

    def test_a_one_key_walk_reverses_to_its_opposite(self):
        self.assertEqual((['w'], [0.747]), self.reverse_walk(['s'], [0.747]))

    def test_reversing_twice_gives_back_the_original_walk(self):
        """The property that makes chaining safe - a walk out and its walk back cancel exactly."""
        keys, times = ['d', 's', 'd'], [0.948, 1.035, 3.083]
        self.assertEqual((keys, times), self.reverse_walk(*self.reverse_walk(keys, times)))

    def test_every_station_walks_keys_that_can_be_undone(self):
        """A station walked with a key the reversal does not know would strand the character part way through the deck."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for station in daily.STATIONS:
            for key in station.keys:
                self.assertIn(key, daily.OPPOSITE_KEYS, f'{station.label} holds {key!r}, which has no opposite to walk back with')


class TestFlowerPatterns(unittest.TestCase):
    """The flower answers with a list rather than a single prompt, and the entry below the one we want throws the grow away.

    `Manage Flower` sits directly above `Make Into Hairflower`, which harvests the flower. The obvious pattern matches both, since Hairflower ends in the
    word the wanted entry is named for.
    """

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def test_manage_flower_matches_its_own_entry(self):
        self.assertIsNotNone(self.daily().MANAGE_FLOWER.search('Manage Flower'))

    def test_manage_flower_survives_ocr_dropping_the_second_word(self):
        """Both other stations allow for OCR splitting a two-word prompt, and this one is read off a denser list than either."""
        self.assertIsNotNone(self.daily().MANAGE_FLOWER.search('Manage'))

    def test_manage_flower_never_matches_make_into_hairflower(self):
        """Hairflower harvests the flower. Taking it instead of watering throws away every day of growth at once."""
        self.assertIsNone(self.daily().MANAGE_FLOWER.search('Make Into Hairflower'))

    def test_water_matches_the_button(self):
        self.assertIsNotNone(self.daily().WATER.search('Water'))

    def test_water_never_matches_the_collection_notice(self):
        """The line "Can be collected after 1 day(s) of watering" runs along the bottom of the same screen."""
        self.assertIsNone(self.daily().WATER.search('Can be collected after 1 day(s) of watering'))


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

    def test_picks_the_button_under_the_named_card(self):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        screen = _CardScreen(self.cards())
        screen.click_card_button(daily.BREAKTHROUGH, daily.PROCEED)
        self.assertEqual([360], [box.y for box in screen.clicked], 'clicked a Proceed belonging to another card')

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


class _Activity:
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

    def test_the_transition_it_bridges_is_longer_than_the_loop_alone_would_survive(self):
        """Without the start wait the loop quits after one empty skip look plus one empty confirm look."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        loop_alone = daily.SCENE_SKIP_TIME_OUT + daily.SUMMARY_CONFIRM_TIME_OUT
        self.assertGreater(6, loop_alone, 'the scripted transition must be one the loop could not have survived on its own')
        self.assertGreaterEqual(daily.ACTIVITY_START_TIME_OUT, 6, 'the start wait must be long enough to cover it')

    def test_a_scene_already_up_is_not_waited_on(self):
        """The normal path costs nothing - the wait returns on the first look and the clock does not move."""
        screen = _Activity(scene_at=0)
        screen.finish_activity('Tea Time')
        self.assertEqual(1, screen.skips)
        self.assertNotIn('Tea Time: no scene started, clearing whatever is on screen instead', screen.logged)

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

    def test_the_summary_is_gone_by_the_time_the_activity_finishes(self):
        """End to end, whichever press clears it."""
        screen = _Activity(scene_at=0, summary_swallows=1)
        screen.finish_activity('Tea Time')
        self.assertFalse(screen.summary_up)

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

    def test_the_deck_is_only_checked_once_per_pass(self):
        """It costs an OCR, so it earns its place by replacing waits rather than adding to them."""
        screen = _Activity(scene_at=0, deck_back_at=0)
        screen.finish_activity('Delicious Cuisine')
        self.assertEqual(1, screen.deck_looks)

    def test_an_activity_still_running_is_not_cut_short(self):
        """The scene has to be skipped and the summary confirmed before the deck comes back."""
        screen = _Activity(scene_at=0, deck_back_at=99)
        screen.finish_activity('Delicious Cuisine')
        self.assertEqual(1, screen.skips)
        self.assertEqual(1, screen.confirms)

    def test_a_scene_that_never_starts_still_clears_the_screen(self):
        """Falling through rather than returning keeps an activity that goes straight to a summary working as before."""
        screen = _Activity(scene_at=999)
        screen.finish_activity('Tea Time')
        self.assertEqual(0, screen.skips)
        self.assertTrue(any('no scene started' in message for message in screen.logged))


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

    def test_a_choice_after_some_dialogue_is_still_found(self):
        """Only the first look waits for the bubbles. The one after a Skip reads once, since the press already slept while the screen settled."""
        screen = _TopicScene(offered_from=1)
        screen.finish_activity('Tea Time', topics=True)
        self.assertEqual([True, False], screen.topic_looks)

    def test_other_activities_never_look_for_topics(self):
        """Each look costs a wait of its own, which the dish has no reason to pay."""
        screen = _TopicScene()
        screen.finish_activity('Delicious Cuisine')
        self.assertEqual([], screen.topic_looks)

    def test_the_drink_asks_for_topics(self):
        task = _Drink(confirms=(True,))
        task.make_drink()
        self.assertTrue(task.topics)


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

    def test_it_opens_on_the_first_press_when_nothing_is_animating(self):
        screen = _Collection()
        self.assertTrue(screen.open_crystal_collection())
        self.assertEqual(1, screen.presses)

    def test_a_press_eaten_by_the_animation_is_repeated(self):
        screen = _Collection(animating_presses=1)
        self.assertTrue(screen.open_crystal_collection())
        self.assertEqual(2, screen.presses, 'the swallowed press was never followed by another')

    def test_it_gives_up_rather_than_pressing_forever(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        screen = _Collection(animating_presses=99)
        self.assertFalse(screen.open_crystal_collection())
        self.assertEqual(base.PRESS_ATTEMPTS, screen.presses)

    def test_a_missing_button_is_not_a_retry(self):
        """No button at all is a different screen, not a press that needs repeating."""
        screen = _Collection(button_present=False)
        self.assertFalse(screen.open_crystal_collection())
        self.assertEqual(0, screen.presses)

    def test_dispatch_runs_only_when_the_button_is_there(self):
        """The button is on screen only while a slot is empty, so its absence means there is nothing to send."""
        self.assertFalse(_Collection().dispatch_crystals())
        self.assertTrue(_Collection(has_dispatch=True).dispatch_crystals())

    def test_dispatch_is_told_apart_from_the_other_buttons_beside_it(self):
        """Claim All and Rewards Preview share the bottom of the same screen, and Crystal Collection is the button that got us here."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertTrue(daily.DISPATCH.search('One-Click Dispatch'))
        for other in ('Claim All', 'Rewards Preview', 'Choose Echelon', 'Crystal Collection'):
            self.assertIsNone(daily.DISPATCH.search(other), f'DISPATCH matches {other!r}')


class TestActiveDishes(unittest.TestCase):
    """The dish buff does not stack, so cooking while one is in effect spends ingredients for nothing.

    The line is read off the bottom of the dish screen, which is also covered in ingredient counters that must not be mistaken for it.
    """

    def parse(self, text):
        return importlib.import_module('src.global.GlobalDailyTask').parse_active_dishes(text)

    def test_a_dish_in_effect_is_counted(self):
        self.assertEqual(1, self.parse('Number of Experimental Dishes that can be effective at once 1/3'))

    def test_no_dish_in_effect_reads_zero(self):
        self.assertEqual(0, self.parse('Number of Experimental Dishes that can be effective at once 0/3'))

    def test_ocr_spacing_still_reads(self):
        self.assertEqual(2, self.parse('effective at once 2 / 3'))

    def test_ingredient_counters_are_not_mistaken_for_it(self):
        """The tiles read "1/20", "0/17" and so on. Matching one of those would skip cooking every run."""
        self.assertIsNone(self.parse('Rarity 1/20 1/17 0/12 0/14 Next'))

    def test_a_missing_line_is_unknown_rather_than_active(self):
        """Returning a truthy value here would skip the dish forever. None means go ahead and find out."""
        self.assertIsNone(self.parse('Select ingredients Cannot Make Dishes'))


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
            'CONFIRM': base.CONFIRM, 'SKIP': base.SKIP,
        }

    def test_nothing_the_flow_clicks_matches_to_battle(self):
        """Starting a battle nobody asked for is the worst thing this flow could do."""
        label = 'To Battle!'
        self.assertIsNotNone(self.daily().TO_BATTLE.search(label), 'TO_BATTLE should describe the button it is named for')
        for name, pattern in self.clickable_patterns().items():
            self.assertIsNone(pattern.search(label), f'{name} matches the To Battle button on the dish summary')

    def test_nothing_the_flow_clicks_matches_cancel(self):
        """Cancel sits beside Confirm on the Caution dialog, and would silently make no drink at all."""
        for name, pattern in self.clickable_patterns().items():
            self.assertIsNone(pattern.search('Cancel'), f'{name} matches the Cancel button beside Confirm')

    def test_nothing_the_flow_clicks_matches_make_into_hairflower(self):
        """Hairflower sits one line below Manage Flower and harvests the flower, throwing away every day of growth at once."""
        for name, pattern in self.clickable_patterns().items():
            self.assertIsNone(pattern.search('Make Into Hairflower'), f'{name} matches the Hairflower entry, which throws the grow away')

    def test_nothing_the_flow_clicks_matches_the_other_flower_entries(self):
        """The rest of the flower's list only rearranges things, but clicking one leaves the flow on a screen it has no way back from."""
        for entry in ('Set growth point', 'Formation', 'Florence'):
            for name, pattern in self.clickable_patterns().items():
                self.assertIsNone(pattern.search(entry), f'{name} matches {entry!r} in the flower list')

    def test_make_does_not_match_the_cooking_screens_prose(self):
        """The cooking screen reads "Cannot Make Dishes", which an unanchored Make would click."""
        self.assertIsNone(self.daily().MAKE.search('Cannot Make Dishes'))

    def test_the_buttons_still_match_themselves(self):
        daily = self.daily()
        base = importlib.import_module('src.global.BaseGlobalTask')
        for pattern, label in ((daily.MAKE, 'Make'), (daily.NEXT, 'Next'), (daily.INVITE, 'Confirm Invite'),
                               (daily.INVITE, 'Invite'), (base.CONFIRM, 'Confirm'), (base.SKIP, 'Skip')):
            self.assertIsNotNone(pattern.search(label), f'{label!r} is a real button and must still be clickable')


class TestEventTickets(unittest.TestCase):
    """Without tickets an event stage cannot be run, so the whole trip through the map and the auto dialog is wasted.

    The count has no label and shares its corner with an icon, so it is read by position out of whatever OCR returns there.
    """

    def parse(self, names):
        return importlib.import_module('src.global.GlobalDailyTask').parse_tickets(names)

    def test_an_empty_count_stops_the_flow(self):
        self.assertEqual(0, self.parse(['0']))

    def test_a_count_is_read(self):
        self.assertEqual(12, self.parse(['12']))

    def test_a_grouped_count_is_read(self):
        """A well-stocked account shows thousands, and OCR keeps the separator."""
        self.assertEqual(1234, self.parse(['1,234']))

    def test_the_icon_beside_it_is_skipped(self):
        """The band holds the ticket icon too, which OCR returns as junk rather than nothing."""
        self.assertEqual(3, self.parse(['\u25a0', '3']))

    def test_the_events_own_text_is_not_mistaken_for_a_count(self):
        self.assertIsNone(self.parse(['SEXTANS', 'Moonshroud Requiem']))

    def test_nothing_readable_is_unknown_rather_than_empty(self):
        """Returning 0 here would skip the event every run, and silently."""
        self.assertIsNone(self.parse([]))


class TestBannerSlots(unittest.TestCase):
    """Which of the home screen banners holds the event is not fixed, and two events can run at once.

    The setting is free text, so it is parsed where it is used rather than on entry - this repo has no config-entry validator.
    """

    def slots(self, option):
        return importlib.import_module('src.global.GlobalDailyTask').parse_banner_slots(option)

    def test_the_default_is_the_top_banner(self):
        """The default has to keep doing what the flow did before there was a setting at all."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertEqual([1], self.slots(daily.BANNER_SLOTS_DEFAULT))

    def test_a_lone_second_slot_is_read(self):
        """The case this setting exists for - one event, sitting below another banner."""
        self.assertEqual([2], self.slots('2'))

    def test_two_slots_run_in_the_order_written(self):
        self.assertEqual([1, 2], self.slots('1,2'))
        self.assertEqual([2, 3], self.slots('2,3'))

    def test_spaces_around_the_numbers_are_ignored(self):
        """Someone typing a list types spaces, and the order they wrote is the order the events are run in."""
        self.assertEqual([2, 1], self.slots(' 2 , 1 '))

    def test_a_repeated_slot_is_only_visited_once(self):
        self.assertEqual([1], self.slots('1,1'))

    def test_settings_that_name_no_usable_slot_are_rejected(self):
        """The flow catches this and says so. Falling back on slot 1 would quietly spend another event's Expenditure."""
        for option in ('', '   ', 'a', '0', '5', '1,', '1;2', '1.5'):
            with self.subTest(option=option):
                with self.assertRaises(ValueError):
                    self.slots(option)


class TestBannerPosition(unittest.TestCase):
    """Only the first banner has a measured position - the rest are stepped down from it, so the step is where this can go wrong."""

    def daily(self):
        return importlib.import_module('src.global.GlobalDailyTask')

    def test_the_first_slot_is_the_measured_point(self):
        """Slot 1 is the default, so it must land exactly where the flow has always clicked."""
        daily = self.daily()
        self.assertEqual(daily.EVENT_BANNER, daily.banner_position(1))

    def test_later_slots_step_down_by_one_pitch_each(self):
        daily = self.daily()
        x, y = daily.EVENT_BANNER
        self.assertEqual((x, y + daily.BANNER_PITCH), daily.banner_position(2))
        self.assertEqual((x, y + 2 * daily.BANNER_PITCH), daily.banner_position(3))

    def test_every_slot_stays_on_screen(self):
        daily = self.daily()
        for slot in range(1, daily.EVENT_SLOTS + 1):
            with self.subTest(slot=slot):
                self.assertLess(daily.banner_position(slot)[1], 1.0, f'slot {slot} would be clicked off the bottom of the frame')


class TestBannerShift(unittest.TestCase):
    """The banner list can sit scrolled, and every slot has to move with it."""

    HEIGHT = 1080

    def shift(self, *lines):
        """The offset read from title lines given as (top, height) pairs in pixels."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        return daily.banner_shift([Box(48, top, 90, height, name='title') for top, height in lines], self.HEIGHT)

    def test_an_unscrolled_title_moves_nothing(self):
        self.assertAlmostEqual(0, self.shift((156, 26)), delta=0.004)

    def test_a_scrolled_two_line_title_is_read_as_one(self):
        """Read off the live home screen: `Anniversary` over `Perks`, with the next banner's title well below."""
        self.assertAlmostEqual(-0.046, self.shift((103, 14), (123, 14), (165, 19)), delta=0.004)

    def test_the_serial_number_above_the_list_is_not_a_title(self):
        self.assertAlmostEqual(0, self.shift((86, 8), (156, 26)), delta=0.004)

    def test_no_title_read_leaves_the_measured_positions(self):
        self.assertEqual(0, self.shift())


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

    def test_the_later_part_wins_once_both_are_open(self):
        """Part 1 is done with by then, so running it again would spend tickets on the wrong stage."""
        picked = self.pick(self.card(self.LEFT_CARD, 1) + self.card(self.RIGHT_CARD, 2))
        self.assertEqual(self.RIGHT_CARD, picked.x)

    def test_a_locked_first_part_is_skipped(self):
        picked = self.pick(self.card(self.LEFT_CARD, 1, locked=True) + self.card(self.RIGHT_CARD, 2))
        self.assertEqual(self.RIGHT_CARD, picked.x)

    def test_every_part_locked_is_nothing_to_open(self):
        """The flow reports no Supply mode rather than clicking a lock and wandering off."""
        self.assertIsNone(self.pick(self.card(self.LEFT_CARD, 1, locked=True) + self.card(self.RIGHT_CARD, 2, locked=True)))

    def test_a_single_unnumbered_card_still_opens(self):
        """An event that does not split into parts has no number to sort on, and its one card is still the card to open."""
        picked = self.pick(self.card(self.LEFT_CARD))
        self.assertEqual(self.LEFT_CARD, picked.x)

    def test_the_rightmost_card_wins_when_no_number_could_be_read(self):
        """OCR mangling both digits leaves the layout as the only evidence, and later parts sit to the right."""
        picked = self.pick(self.card(self.LEFT_CARD) + self.card(self.RIGHT_CARD))
        self.assertEqual(self.RIGHT_CARD, picked.x)

    def test_a_lock_notice_belonging_to_something_else_does_not_close_a_card(self):
        """The band is measured to exclude the mode entries up the sides of the page, but one leaking in must not cost the run."""
        picked = self.pick(self.card(self.LEFT_CARD, 1) + [self.text(1000, 'Not enabled')])
        self.assertEqual(self.LEFT_CARD, picked.x)

    def test_a_part_with_nothing_cleared_is_passed_over(self):
        """A `Supply 0%` card has no stage that offers Auto, so the part behind it is the one to run."""
        later = [self.text(self.RIGHT_CARD, 'Chiral Redundancy - Part 2'), self.text(self.RIGHT_CARD, 'Supplies 0%')]
        self.assertEqual(self.LEFT_CARD, self.pick(self.card(self.LEFT_CARD, 1) + later).x)

    def test_a_page_with_no_supplies_link_is_nothing_to_open(self):
        self.assertIsNone(self.pick([self.text(self.LEFT_CARD, 'Chiral Redundancy - Part 1'), self.text(self.LEFT_CARD, 'Story 100%')]))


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
        """Stand in for the landing page read. A part card reads "Supplies", the older layout's button reads "Supply"."""
        if not self.entry_found:
            return None
        return Box(433, 954, 120, 30, name='Supplies 0%' if self.parts else 'Supply')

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

    def test_the_part_card_is_opened_before_the_tab_is_pressed(self):
        page = _EventPage(parts=True)
        page.open_supply_map()
        self.assertEqual(1, page.card_clicks)
        self.assertTrue(any('splits into parts' in line for line in page.logged))

    def test_the_older_layout_presses_its_button_without_opening_a_card(self):
        """That layout's Supply button is already the way to the map, so there is no card in front of it."""
        page = _EventPage(parts=False)
        self.assertTrue(page.open_supply_map())
        self.assertEqual(0, page.card_clicks)
        self.assertEqual(1, page.presses)

    def test_the_map_is_given_time_to_draw_before_it_is_read(self):
        """The caller reads the stage codes straight after this, and a map still fading in shows the Story codes it is replacing."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        page = _EventPage()
        page.open_supply_map()
        self.assertEqual(base.PAGE_DRAW_PAUSE, page.settled)

    def test_a_page_neither_layout_recognised_is_not_a_retry(self):
        """Nothing to press is a different screen, not a press that needs repeating."""
        page = _EventPage(entry_found=False)
        self.assertFalse(page.open_supply_map())
        self.assertEqual(0, page.presses)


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

    def test_a_map_at_its_end_takes_one_swipe(self):
        """The map stops moving the first time it is swiped, and a second look is enough to say so."""
        game = _SupplyMap(RELEASE_SUPPLY_READ)
        game.last_supply_stage()
        self.assertEqual(1, game.swipes)

    def test_a_map_that_scrolls_is_followed_to_its_end(self):
        """A map that opens part way along moves under the swipe, and the stage it settles on is the last one."""
        start = _stage_row(('KF-1-1', 388), ('KF-1-2', 848), ('KF-1-3', 1312))
        end = _stage_row(('KF-1-3', 160), ('KF-1-4', 620), ('KF-1-5', 1080))
        game = _SupplyMap(start, end, end)
        stage = game.last_supply_stage()
        self.assertEqual('KF-1-5', stage.name)
        self.assertEqual(2, game.swipes)

    def test_a_map_with_no_labels_is_not_a_stage(self):
        """Stars and the cut-off edge of the stage before are all that is left, and neither opens anything."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        game = _SupplyMap(_stage_row(('2', 6), ('米米', 732), ('5', 1390)))
        self.assertIsNone(game.last_supply_stage())
        self.assertEqual(daily.STAGE_SWIPES, game.swipes)


class _Commissions:
    """A stand-in for the task, recording how each press through the commissions navigation was made.

    Borrows the real method for the same reason `_CardScreen` does. `pause` defaults to None here so a press that was left to the real default can be told
    apart from one that asked for a value.
    """

    open_regular_commissions = BaseGlobalTask.open_regular_commissions

    def __init__(self):
        self.presses = []
        self.box = types.SimpleNamespace(top=None)
        self.nav_strip = None

    def click_ocr_word(self, match, box=None, time_out=5, after_sleep=0, pause=None, raise_if_not_found=False):
        self.presses.append({'after_sleep': after_sleep, 'pause': pause})
        return [Box(1341, 1007, 220, 60, name='Commissions Platoon')]


class TestCommissionsNavigation(unittest.TestCase):
    """Getting to Boundary Push took nine seconds, most of it waiting out guesses at how long a page takes to draw.

    Both callers follow this with a wait for their own entry - Boundary Push, Peak Value - and those return the moment it is on screen.
    """

    def test_how_each_press_through_the_navigation_is_made(self):
        """Neither sleeps - both callers follow this with a wait for their own entry. The first does not pause either, being on the still home screen, while
        the second lands on a page still coming up and is left at the default that pauses.
        """
        nav = _Commissions()
        nav.open_regular_commissions()
        self.assertEqual([{'after_sleep': 0, 'pause': 0}, {'after_sleep': 0, 'pause': None}], nav.presses)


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

    def test_the_probe_reads_the_screen_once_rather_than_waiting_on_it(self):
        """`wait_ocr` has no gap between checks, so even a one-second budget spends it re-reading a home screen that has already answered."""
        entry = _ModeEntry(on_rail=False)
        entry.open_commission_mode(re.compile('Peak Value'))
        self.assertEqual(1, entry.actions.count('probe'), 'the probe should be a single read, not a poll')

    def test_navigation_that_fails_stops_before_looking_for_the_entry(self):
        entry = _ModeEntry(on_rail=False, navigates=False)
        self.assertFalse(entry.open_commission_mode(re.compile('Peak Value')))
        self.assertEqual(['probe', 'commissions'], entry.actions)

    def test_an_entry_missing_after_navigating_gives_up(self):
        entry = _ModeEntry(on_rail=False, entry_after_navigating=False)
        self.assertFalse(entry.open_commission_mode(re.compile('Peak Value')))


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

    def test_a_real_count_is_taken_at_once(self):
        page = _Tickets(3)
        self.assertFalse(page.no_event_tickets())
        self.assertEqual(1, page.looks, 'any count but 0 lets the run go ahead, so there is nothing to confirm')

    def test_a_zero_caught_mid_draw_is_not_acted_on(self):
        """The reported bug: the corner had not finished drawing, and the second look reads what is really there."""
        page = _Tickets(0, 3)
        self.assertFalse(page.no_event_tickets())
        self.assertEqual(2, page.looks)

    def test_an_event_that_really_is_spent_still_stops_the_run(self):
        page = _Tickets(0, 0)
        self.assertTrue(page.no_event_tickets())

    def test_an_unreadable_count_is_unknown_rather_than_empty(self):
        """Stopping here would skip the event every run, and silently."""
        page = _Tickets(None)
        self.assertFalse(page.no_event_tickets())
        self.assertEqual(1, page.looks)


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
                                     sleep=mock.Mock(side_effect=lambda seconds: clock.__setitem__('now', clock['now'] + seconds)))
        with mock.patch.object(base.time, 'time', lambda: clock['now']):
            base.BaseGlobalTask.go_home(task)
        return task, looks

    def per_press(self):
        """How many looks one press gets before its window runs out."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        return int(base.HOME_BUTTON_TIME_OUT / base.HOME_BUTTON_CHECK_INTERVAL) + 1

    def test_it_stops_as_soon_as_the_button_takes(self):
        task, looks = self.go_home([True])
        self.assertEqual(1, len(looks))
        task.ensure_main.assert_not_called()

    def test_it_waits_between_looks_rather_than_spinning(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        task, looks = self.go_home([])
        self.assertLessEqual(len(looks), self.per_press(), 'polling faster than the interval wastes OCR on an unchanged screen')
        self.assertGreater(len(looks), 1, 'it should look more than once before giving up')
        self.assertEqual(base.HOME_BUTTON_PRESSES, task.click_relative.call_count)

    def test_the_button_is_pressed_at_least_twice(self):
        """Pinned to a number, not just to the constant.

        The other tests here compare what happened against `HOME_BUTTON_PRESSES`, so they agree with themselves whatever it is set to. Dropping it to one
        would put back the original bug - a swallowed press reading as a dead button - without failing any of them.
        """
        base = importlib.import_module('src.global.BaseGlobalTask')
        self.assertGreaterEqual(base.HOME_BUTTON_PRESSES, 2, 'one press is swallowed by a reward overlay, so a second is what makes this work')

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

    def test_it_falls_back_to_backing_out(self):
        """Screens without a home button are normal - the event map is one - so this is not an error."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        task, _ = self.go_home([])
        self.assertEqual(base.HOME_BUTTON_PRESSES, task.click_relative.call_count, 'every press in the budget should be spent before backing out')
        task.ensure_main.assert_called_once()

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

    def test_a_class_that_was_wrapped_reports_itself_hidden(self):
        region = self.region()

        class Parent:
            pass

        setattr(Parent, region.HIDDEN_MARKER, True)
        self.assertTrue(region.already_hidden(Parent))

    def test_a_subclass_of_a_wrapped_class_is_not_reported_hidden(self):
        """Without this, every single-flow task is skipped and shows up in the wrong region."""
        region = self.region()

        class Parent:
            pass

        setattr(Parent, region.HIDDEN_MARKER, True)

        class Child(Parent):
            pass

        self.assertFalse(region.already_hidden(Child))

    def test_an_untouched_class_is_not_reported_hidden(self):
        class Fresh:
            pass

        self.assertFalse(self.region().already_hidden(Fresh))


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

    def drawn_detail(self, detail):
        """Run the wrapped `TaskDetail.refresh` over `detail` and return its Run button."""
        self.drawn(self.start_lock()._locking_detail_refresh, detail)
        return detail.run_button

    def test_another_running_task_locks_the_row(self):
        idle, running = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=True, name='Global Daily')
        button = self.drawn_row(self.row(idle, [idle, running]))
        button.setEnabled.assert_called_once_with(False)
        button.setToolTip.assert_called_once_with('Global Daily is running. Stop it first.')

    def test_another_running_task_locks_the_detail_pane(self):
        """The detail pane has its own Run button, and it starts the same queue the row button does."""
        idle, running = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=True, name='Global Daily')
        button = self.drawn_detail(self.detail(idle, [idle, running]))
        button.setEnabled.assert_called_once_with(False)
        button.setToolTip.assert_called_once_with('Global Daily is running. Stop it first.')

    def test_nothing_running_unlocks_the_row_and_keeps_its_tooltip(self):
        """The framework has just set the row's own tooltip, so unlocking must not blank it."""
        idle, other = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=False)
        button = self.drawn_row(self.row(idle, [idle, other]))
        button.setEnabled.assert_called_once_with(True)
        button.setToolTip.assert_called_once_with('Start')

    def test_nothing_running_clears_the_detail_pane(self):
        """The framework never sets a tooltip on the Run button, so a stale lock message would otherwise stay."""
        idle, other = types.SimpleNamespace(enabled=False), types.SimpleNamespace(enabled=False)
        button = self.drawn_detail(self.detail(idle, [idle, other]))
        button.setEnabled.assert_called_once_with(True)
        button.setToolTip.assert_called_once_with('')

    def test_a_row_whose_own_task_is_busy_stays_clickable(self):
        """Its button reads Stop or Resume, and it may have been locked until the moment its own task was started from elsewhere."""
        paused, queued = types.SimpleNamespace(enabled=True), types.SimpleNamespace(enabled=True, name='Global Weekly')
        self.drawn_row(self.row(paused, [paused, queued])).setEnabled.assert_called_once_with(True)

    def test_a_trigger_row_is_left_alone(self):
        """Trigger rows have an on/off switch and no button to lock."""
        idle = types.SimpleNamespace(enabled=False)
        self.assertIsNone(self.drawn_row(self.row(idle, [idle], is_trigger=True)))

    def test_a_detail_pane_with_no_one_time_task_is_left_alone(self):
        """The pane starts empty, and for a trigger task its Run button is hidden."""
        self.drawn_detail(self.detail(None, [])).setEnabled.assert_not_called()
        idle = types.SimpleNamespace(enabled=False)
        self.drawn_detail(self.detail(idle, [idle], is_trigger=True)).setEnabled.assert_not_called()

    def test_one_task_changing_redraws_every_row(self):
        """The framework redraws only the changed task's row, which would leave the others unlocked until the next one-second tick."""
        original = mock.Mock()
        page, task = object(), object()
        self.start_lock()._redrawing_every_row(original)(page, task)
        original.assert_called_once_with(page)

    def test_the_framework_still_redraws_every_row_when_given_no_task(self):
        """The lock asks for this redraw when any task changes. If an ok-script upgrade drops it, locks would lag behind the running task."""
        import inspect

        from ok.ui.qt.tasks.tasks_page import TasksPage

        self.assertIn('for row in self.rows.values():', inspect.getsource(TasksPage._on_task_event))

    def test_the_tooltip_is_translated_for_the_cn_client(self):
        """The lock runs in both regions, so the Chinese catalog has to carry its tooltip too."""
        import polib

        catalog = polib.pofile('i18n/zh_CN/LC_MESSAGES/ok.po')
        entry = catalog.find(self.start_lock().LOCKED_TEXT)
        self.assertIsNotNone(entry, 'the zh_CN catalog has no entry for the locked Start tooltip')
        self.assertIn('{task_name}', entry.msgstr)

    def test_the_framework_widgets_are_wrapped_once(self):
        """Region setup runs on every app start, so a second `apply` must not stack another wrapper."""
        from ok.ui.qt.tasks.tasks_page import TaskDetail, TaskRow, TasksPage

        self.start_lock().apply()
        wrapped = TaskRow.refresh, TaskDetail.refresh, TasksPage._on_task_event
        self.start_lock().apply()
        self.assertEqual(wrapped, (TaskRow.refresh, TaskDetail.refresh, TasksPage._on_task_event))
        self.assertIn(self.start_lock().MARKER, TaskRow.__dict__)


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

    def test_diagnosis_moves_only_on_global(self):
        """On CN the Flow Checks page does not exist, so Diagnosis stays where upstream put it."""
        region = importlib.import_module('src.region')
        for region_name, moves in (('Global', True), ('CN', False)):
            with self.subTest(region_name), mock.patch.object(region, '_move_diagnosis_to_checks') as move:
                self.applied(region_name)
                self.assertEqual(moves, move.called)

    def test_global_drops_the_cn_trigger_tasks(self):
        self.assertEqual([], self.applied('Global')['trigger_tasks'])

    def test_cn_keeps_its_trigger_tasks(self):
        self.assertEqual(self.config()['trigger_tasks'], self.applied('CN')['trigger_tasks'])

    def test_only_our_own_interaction_is_offered_in_either_region(self):
        """`GfInteraction` is built on the Genshin choice and adds the session mouse, so offering the plain one only offers a way to lose that."""
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertEqual(['GfInteraction'], self.applied(region_name)['windows']['interaction'])

    def test_all_tab_icon_is_only_set_on_global(self):
        """CN keeps the framework's own tabs, as its tasks are upstream's."""
        self.assertIn('all', self.applied('Global')['task_category_icons'])
        self.assertNotIn('task_category_icons', self.applied('CN'))

    def test_no_category_colours_are_set(self):
        """The framework would tint any icon whose category has a colour down to one colour, which undoes the two-tone icons."""
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertNotIn('task_category_colors', self.applied(region_name))

    def test_tab_changes_only_apply_on_global(self):
        """CN has no Global Checks tab to open on."""
        region = importlib.import_module('src.region')
        for region_name, applies in (('Global', True), ('CN', False)):
            with self.subTest(region_name), mock.patch.object(region.task_tabs, 'apply') as apply:
                self.applied(region_name)
                self.assertEqual(applies, apply.called)

    def test_info_table_changes_only_apply_on_global(self):
        """CN's tasks write upstream's own Info rows, which were laid out for the framework's table."""
        region = importlib.import_module('src.region')
        for region_name, applies in (('Global', True), ('CN', False)):
            with self.subTest(region_name), mock.patch.object(region.info_table, 'apply') as apply:
                self.applied(region_name)
                self.assertEqual(applies, apply.called)

    def test_upstreams_tabs_are_dropped_in_either_region(self):
        """Both are built on `ok.gui` and qfluentwidgets, which ok-script 3 removed, so registering either crashes the app at startup."""
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertEqual([], self.applied(region_name)['custom_tabs'])

    def test_the_window_cannot_shrink_below_what_the_tasks_page_needs(self):
        """At upstream's 600x450 the detail pane slides over the task list. The default size must stay untouched, and both regions share the page."""
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertEqual({'width': 1200, 'height': 800, 'min_width': 1000, 'min_height': 600}, self.applied(region_name)['window_size'])

    def test_the_game_is_named_for_the_run_bar_in_either_region(self):
        for region_name in ('Global', 'CN'):
            with self.subTest(region_name):
                self.assertEqual("Girls' Frontline 2", self.applied(region_name)['game_name'])

    def test_the_about_links_point_at_the_fork_in_either_region(self):
        """Upstream's community links stay, and a language without a FAQ button does not gain one."""
        fork = 'https://github.com/steve1316/ok-gf2-english'
        for region_name in ('Global', 'CN'):
            links = self.applied(region_name)['links']
            with self.subTest(region_name):
                self.assertEqual(fork, links['default']['github'])
                self.assertTrue(links['default']['faq'].startswith(fork))
                self.assertEqual('https://discord.gg/x', links['default']['discord'])
                self.assertEqual({'github': fork}, links['zh_CN'])

    def test_the_app_is_named_after_the_fork_in_either_region(self):
        for region_name in ('Global', 'CN'):
            self.assertEqual('ok-gf2-english', self.applied(region_name)['gui_title'])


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

    def test_an_interaction_without_a_release_is_tolerated(self):
        """An interaction picked on the Start tab need not offer the same surface."""
        self.base().BaseGlobalTask.release_mouse(self.task(types.SimpleNamespace()))

    def test_a_refused_release_is_logged_rather_than_raised(self):
        """The same contention that broke the swipe can refuse the release, and there is nothing left to abort."""
        release = mock.Mock(side_effect=pywintypes.error(0, 'SetCursorPos', ''))
        task = self.task(types.SimpleNamespace(mouse_up=release))
        self.base().BaseGlobalTask.release_mouse(task)
        task.log_info.assert_called_once()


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

    def test_a_successful_action_passes_its_result_through(self):
        task = self.task()
        self.assertEqual('clicked', self.base().BaseGlobalTask.despite_cursor_error(task, lambda: 'clicked', 'click'))
        task.recover_cursor.assert_not_called()

    def test_other_errors_still_surface(self):
        """Swallowing everything here would hide real bugs behind a message about the mouse."""
        with self.assertRaises(ValueError):
            self.base().BaseGlobalTask.despite_cursor_error(self.task(), self.raiser(ValueError('a real bug')), 'click')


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

    def test_an_argument_named_like_the_wrapper_itself_is_still_passed_through(self):
        """Positional-only parameters are what make this safe, so a caller with an `action` or `label` cannot collide either."""
        seen = {}
        self.base().BaseGlobalTask.despite_cursor_error(
            self.task(), lambda **kwargs: seen.update(kwargs), 'swipe', action='x', label='y')
        self.assertEqual({'action': 'x', 'label': 'y'}, seen)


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

    def test_input_is_unblocked_even_when_there_is_no_cursor_to_restore(self):
        task = self.task(cursor_position=None)
        self.recover(task, mock.Mock(side_effect=AssertionError('should not be called')))
        task.executor.interaction.unblock_input.assert_called_once()

    def test_the_cursor_move_is_retried_until_it_takes(self):
        """The reason it failed is that the mouse was in use, which passes on its own."""
        task = self.task()
        attempts = []

        def set_cursor(position):
            attempts.append(position)
            if len(attempts) < 3:
                raise pywintypes.error(0, 'SetCursorPos', '')

        self.recover(task, set_cursor)
        self.assertEqual([(10, 20)] * 3, attempts)
        self.assertEqual(2, task.sleep.call_count, 'it should wait between attempts rather than spin')

    def test_giving_up_is_logged_and_not_raised(self):
        """The action this belonged to already happened, so there is nothing left to abort."""
        task = self.task()
        base = self.base()
        clock = iter([0] + [base.CURSOR_RESTORE_SECONDS + 1] * 50)
        with mock.patch.object(base.time, 'time', lambda: next(clock)):
            self.recover(task, mock.Mock(side_effect=pywintypes.error(0, 'SetCursorPos', '')))
        task.log_info.assert_called_once()


class TestDailyCounter(unittest.TestCase):
    """Each Crew Deck activity runs once a day, and its prompt says whether it has been used.

    Getting this backwards would either skip an available activity every day, or walk to a spent one and click through screens that do nothing.
    """

    def parse(self, text):
        return importlib.import_module('src.global.GlobalDailyTask').parse_uses_left(text)

    def test_a_spent_station_has_nothing_left(self):
        self.assertEqual(0, self.parse('Tea Time 1/1'))

    def test_an_untouched_station_has_a_use_left(self):
        self.assertEqual(1, self.parse('Tea Time 0/1'))

    def test_a_counter_split_by_ocr_still_reads(self):
        """OCR spaces the slash out sometimes, and returns the label and counter as separate boxes that get joined."""
        self.assertEqual(2, self.parse('Delicious Cuisine 0 / 2'))

    def test_a_prompt_with_no_counter_is_unknown_rather_than_spent(self):
        """Returning 0 here would silently skip the activity every run. None means go ahead and find out."""
        self.assertIsNone(self.parse('Makiatto'))
        self.assertIsNone(self.parse('Tea Time'))


class _Deck:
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

    def test_a_grey_icon_is_not_lit(self):
        """The measured colour of the unlit icon, which is neutral rather than merely darker."""
        self.assertFalse(self.daily().buff_is_lit(self.patch((88, 87, 86))))

    def test_the_channels_are_read_in_capture_order(self):
        """Frames arrive BGR. Reading them as RGB inverts the whole check silently, so the same triple has to answer both ways round."""
        daily = self.daily()
        self.assertTrue(daily.buff_is_lit(self.patch((138, 104, 48))))
        self.assertFalse(daily.buff_is_lit(self.patch((48, 104, 138))))

    def test_a_dark_blue_tinted_patch_is_not_lit(self):
        """Blue enough against red to pass the margin, too dark to be the icon. This is the only thing the floor is there for."""
        self.assertFalse(self.daily().buff_is_lit(self.patch((60, 20, 10))))

    def test_an_empty_patch_is_not_lit(self):
        """A region cropped clean off the edge of the frame is unknown, and unknown has to walk rather than skip."""
        self.assertFalse(self.daily().buff_is_lit(np.zeros((0, 0, 3), dtype=np.uint8)))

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

    def test_a_tinted_background_is_told_apart_from_a_lit_icon_by_saturation(self):
        """A lit icon is saturated blue, roughly 90 above red. A room merely lit blue is about 22 above it, which is the whole distinction."""
        daily = self.daily()
        self.assertGreater(daily.BUFF_BLUE_MARGIN, 25, 'a blue-lit room clears a margin of 25 without any buff being up')
        self.assertLess(daily.BUFF_BLUE_MARGIN, 90, 'the lit icon itself sits about 90 above red and has to keep clearing it')

    def test_the_regions_land_on_the_icons_at_another_window_size(self):
        """The fractions were measured off a 1920x1080 capture. This frame is the same deck at 1280x720, so a region that only works at one size fails here."""
        deck = _Deck(self.fixture('crew_deck_drink_buff_only'))
        self.assertEqual({'Tea Time': True, 'Delicious Cuisine': False}, deck.read_activity_buffs())

    def test_a_missing_frame_reads_as_unknown_rather_than_down(self):
        """An empty answer walks every station, which is the old behaviour. Answering False for each would skip the lot."""
        self.assertEqual({}, _Deck(None).read_activity_buffs())

    def test_the_measured_fraction_is_reported_alongside_the_verdict(self):
        """A false reading silently skips an activity for the day, so the number behind the verdict has to be in the log to diagnose one."""
        daily = self.daily()
        self.assertGreater(daily.blue_fraction(self.fixture('crew_deck_drink_buff_lit')), daily.BUFF_LIT_FRACTION)
        self.assertEqual(0.0, daily.blue_fraction(self.fixture('crew_deck_food_buff_unlit')))

    def test_a_real_reading_is_nowhere_near_the_threshold(self):
        """Lit icons measure about 0.19 to 0.33 and every unlit one exactly 0.0, so the threshold sits in open space rather than between close neighbours."""
        daily = self.daily()
        for name in ('crew_deck_drink_buff_lit', 'crew_deck_food_buff_lit'):
            self.assertGreater(daily.blue_fraction(self.fixture(name)), daily.BUFF_LIT_FRACTION * 1.5, f'{name} should read solidly lit')
        for name in ('crew_deck_food_buff_unlit', 'crew_deck_food_buff_unlit_lounge', 'crew_deck_drink_buff_unlit_lounge'):
            self.assertEqual(0.0, daily.blue_fraction(self.fixture(name)), f'{name} has no saturated blue in it at all')

    def test_every_station_carries_an_icon_or_says_it_has_none(self):
        """A station either names a region to read or opts out in so many words with None. A wrong-length tuple is neither, and would read the wrong corner."""
        for station in self.daily().STATIONS:
            if station.buff_icon is not None:
                self.assertEqual(4, len(station.buff_icon), f'{station.label} needs a left-top-right-bottom icon region')

    def test_a_station_without_an_icon_is_left_out_of_the_reading(self):
        """Watering grants no buff, so there is no icon to read. Reporting it as not up would be right by accident, and as up would skip the walk forever."""
        lit = _Deck(self.fixture('crew_deck_drink_buff_only')).read_activity_buffs()
        self.assertNotIn('Water Flower', lit)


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

    def test_it_walks_the_recorded_route(self):
        """Measured with tools/record_walk.py against the pot moved to the Hangar Passage: right, back, right again."""
        self.assertEqual(['d', 's', 'd'], self.station().keys)

    def test_it_is_visited_last(self):
        """It is the only station that always costs its walk, so the two that can be ruled out from the entrance are tried first."""
        self.assertEqual('Water Flower', self.daily().STATIONS[-1].label)

    def test_it_carries_no_buff_icon(self):
        self.assertIsNone(self.station().buff_icon)

    def test_its_default_walk_names_a_duration_for_every_key(self):
        """A default naming fewer durations than the walk has keys would pad with taps and land the character short of the flower."""
        station = self.station()
        defaults = {key: value for key, value, _ in self.daily().WALK_OPTIONS}
        self.assertEqual(len(station.keys), len(defaults[station.config_key].split('-')))

    def test_every_station_toggle_names_a_setting_that_exists(self):
        """A toggle with no setting behind it reads as off on every run, so the station silently never happens and nothing says why."""
        daily = self.daily()
        defined = {key for key, _, _ in daily.STATION_TOGGLES}
        for station in daily.STATIONS:
            if station.toggle is not None:
                self.assertIn(station.toggle, defined, f'{station.label} names a toggle no setting defines')

    def test_every_toggle_setting_belongs_to_a_station(self):
        """The other way round is a knob in the settings panel that switches nothing."""
        daily = self.daily()
        claimed = {station.toggle for station in daily.STATIONS}
        for key, _, _ in daily.STATION_TOGGLES:
            self.assertIn(key, claimed, f'{key!r} is a setting no station reads')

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

    def test_no_buffs_up_walks_to_both_inside_one_entry(self):
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual(['Tea Time', 'Delicious Cuisine'], task.opened)
        self.assertEqual(1, task.entries, 'the walk back to the entrance replaces leaving and coming in again between stations')
        self.assertEqual(1, task.reads, 'the icons are read once for the run, not once per entry')

    def test_one_buff_up_skips_only_its_own_trip(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual(['Delicious Cuisine'], task.opened)
        self.assertEqual([['s', 'd']], task.walked)
        self.assertEqual(1, task.entries, 'the skipped station left the character at the entrance, so no second entry is needed')

    def test_the_second_buff_being_up_costs_no_entry_of_its_own(self):
        """The reading is already in hand by then, so the spent station has to be ruled out before the deck is opened rather than after."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': True}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual(['Tea Time'], task.opened)
        self.assertEqual(1, task.entries, 'entering only to read a cached answer and back straight out is the trip this saves')
        self.assertEqual(1, task.exits)

    def test_a_deck_that_will_not_open_gives_up_without_reading_icons(self):
        task = _Trips(can_enter=False)
        task.crew_deck()
        self.assertEqual(0, task.reads)
        self.assertEqual([], task.opened)

    def test_a_broken_walk_setting_skips_its_station_without_entering(self):
        """The setting is checked before the deck is opened, so a bad one costs nothing and leaves the other station alone."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False},
                      config={**DECK_CONFIG, 'Water Flower': False, 'Tea Time Walk': 'not-a-number'})
        task.crew_deck()
        self.assertEqual(['Delicious Cuisine'], task.opened)
        self.assertEqual(1, task.entries)


class _Flower:
    """A stand-in for the daily task showing a scripted flower screen, recording what the watering flow clicks.

    Borrows the real methods the way the other Crew Deck harnesses do, since nothing here needs a live executor - the flow only reads one counter, clicks one
    button, and backs out.
    """

    water_flower = GlobalDailyTask.water_flower
    uses_left = GlobalDailyTask.uses_left
    close_flower_screen = GlobalDailyTask.close_flower_screen
    confirm_watered = GlobalDailyTask.confirm_watered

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


class _Shop:
    """A stand-in for the daily task on the shop's tab strip, recording which tabs get opened."""

    shopping = GlobalDailyTask.shopping
    tab_has_badge = GlobalDailyTask.tab_has_badge
    claim_free_boxes = GlobalDailyTask.claim_free_boxes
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

    def claim_free_box(self):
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

    def test_no_tab_is_opened_once_everything_is_claimed(self):
        task = _Shop('shop_tabs_no_badge')
        task.shopping()
        self.assertEqual([], task.opened)
        self.assertIn('claimed 0 free supply box(es)', task.logged)

    def test_the_skip_is_logged_with_its_reading(self):
        """A wrongly skipped tab loses a free box without a word otherwise, so the log has to show what was measured."""
        task = _Shop('shop_tabs_no_badge')
        task.shopping()
        self.assertEqual(2, len([line for line in task.logged if 'no badge' in line and '0.000' in line]))

    def test_a_split_label_finds_the_same_badge(self):
        """OCR splits these labels unpredictably, and the first word starts in the same place either way."""
        labels = (('Treasured', 610, 110), ('Gift Pack', 730, 104), ('Regular', 892, 86), ('Gift Pack', 985, 105))
        task = _Shop('shop_tabs_regular_badged', labels=labels)
        task.shopping()
        self.assertEqual(['Regular'], task.opened)

    def test_two_tabs_merged_into_one_box_still_find_the_right_badge(self):
        """The word's own share of a merged box is where its tab starts, the same reasoning `click_ocr_word` uses for the bottom nav."""
        name = 'Treasured Gift Pack Regular Gift Pack'
        task = _Shop('shop_tabs_regular_badged', labels=((name, 610, 480),))
        self.assertFalse(task.tab_has_badge(task.labels[0], re.compile('Treasured', re.I)))
        self.assertTrue(task.tab_has_badge(task.labels[0], re.compile('Regul', re.I)))

    def test_with_no_frame_the_tab_is_opened_anyway(self):
        """Unknown is not empty. Skipping on a missing frame would quietly lose both free boxes."""
        task = _Shop(None)
        task.shopping()
        self.assertEqual(['Treasured Gift Pack', 'Regular Gift Pack'], task.opened)

    def test_a_missing_tab_is_still_reported(self):
        task = _Shop('shop_tabs_no_badge', labels=(('Regular Gift Pack', 892, 198),))
        task.shopping()
        self.assertTrue([line for line in task.logged if 'Could not find' in line])
        self.assertEqual(1, len(task.dumped))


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

    def test_free_packs_stays_in_the_shop_when_the_wishlist_is_next(self):
        task = _Shop('shop_tabs_no_badge')
        task.config = {'Buy Wishlist Items': True}
        task.shopping()
        self.assertEqual(0, task.homes, 'went home only to walk straight back into the shop')
        self.assertTrue(task.parked, 'a run that ends here has to know to go home')

    def test_free_packs_goes_home_when_the_wishlist_is_off(self):
        """Event Supply comes next then, and it starts from the home screen."""
        task = _Shop('shop_tabs_no_badge')
        task.config = {'Buy Wishlist Items': False}
        task.shopping()
        self.assertEqual(1, task.homes)
        self.assertFalse(task.parked)

    def test_the_wishlist_opens_from_the_shop_it_was_left_in(self):
        entry = _WishlistEntry(parked=True, showing=True)
        self.assertTrue(entry.open_wishlist())
        self.assertEqual(['probe', 'wishlist'], entry.actions)

    def test_a_parked_shop_without_the_button_falls_back_to_the_home_route(self):
        """A popup left over from a claim can hide the button. Going home clears it, and that is no worse than before."""
        entry = _WishlistEntry(parked=True, showing=False)
        self.assertTrue(entry.open_wishlist())
        self.assertEqual(['probe', 'home', 'shop', 'wishlist'], entry.actions)

    def test_from_home_there_is_nothing_to_probe(self):
        """Run on its own or with free packs off, the home screen is up, and a read for a shop button there is a wasted OCR pass."""
        entry = _WishlistEntry(parked=False)
        self.assertTrue(entry.open_wishlist())
        self.assertEqual(['shop', 'wishlist'], entry.actions)


class TestWaterFlower(unittest.TestCase):
    """Watering is the one activity with no scene behind it - the counter under the button simply ticks over.

    That is also the only thing that says the flower has been watered today, since watering grants no buff and lights nothing at the entrance.
    """

    def test_it_waters_when_the_day_is_unspent(self):
        task = _Flower(counter='0/1')
        self.assertTrue(task.water_flower())
        self.assertEqual(['Water'], task.clicked)

    def test_it_does_not_water_twice_in_a_day(self):
        """The counter reads used-of-allowed, the same way the station prompts do, so 1/1 means today's watering is already gone."""
        task = _Flower(counter='1/1')
        self.assertTrue(task.water_flower())
        self.assertEqual([], task.clicked, 'clicking a spent Water button spends the trip through its screens for nothing')

    def test_an_unreadable_counter_waters_rather_than_skipping(self):
        """Unknown is not spent. Skipping on a counter OCR could not read would quietly stop watering altogether."""
        task = _Flower(counter='', after='')
        self.assertTrue(task.water_flower())
        self.assertEqual(['Water'], task.clicked)

    def test_a_press_that_did_not_take_is_reported_rather_than_assumed_done(self):
        """It used to log "watered" straight after the click. A press the game swallowed then read as a watered flower and nothing said otherwise."""
        task = _Flower(counter='0/1', after='0/1')
        self.assertFalse(task.water_flower())
        self.assertTrue(task.dumped, 'the screen that did not take the press should be kept')

    def test_a_covered_screen_counts_as_the_press_having_taken(self):
        """The look after the press lands on "Watering..." or Items Obtained, which hide the counter. That is the proof, not a reason to warn."""
        task = _Flower(counter='0/1', after='', covered=True)
        self.assertTrue(task.water_flower())
        self.assertIn('Water Flower: watered.', task.logged)
        self.assertFalse([line for line in task.logged if 'could not be read' in line])

    def test_a_missed_button_read_cannot_call_a_dry_flower_watered(self):
        """The counter still reading unspent outranks OCR having missed the word Water."""
        task = _Flower(counter='0/1', after='0/1', covered=True)
        self.assertFalse(task.water_flower())
        self.assertNotIn('Water Flower: watered.', task.logged)

    def test_a_counter_unreadable_after_the_press_is_taken_on_trust(self):
        """The press landed on a Water button that was there. Failing it because OCR missed the counter would call a watered flower dry."""
        task = _Flower(counter='0/1', after='')
        self.assertTrue(task.water_flower())
        self.assertEqual([], task.dumped)
        # One read before the press, then one for each look after it.
        self.assertEqual(3, task.counter_reads)
        self.assertEqual(1, len([line for line in task.logged if 'could not be read' in line]))

    def test_a_missing_button_is_reported_rather_than_assumed_done(self):
        """A screen with no Water button is not a watered flower, and the run should say what was on screen instead."""
        task = _Flower(has_button=False)
        self.assertFalse(task.water_flower())
        self.assertTrue(task.dumped, 'the unexplained screen should be kept')

    def test_it_backs_out_to_the_walkable_deck(self):
        """The walk back to the entrance starts from the deck, not from the flower screen, so this has to close itself."""
        task = _Flower(walkable_after=1)
        task.water_flower()
        self.assertEqual(1, task.backs)

    def test_it_keeps_pressing_while_the_animation_swallows_escape(self):
        """Watering plays an animation that eats Escape for several seconds, so the press that closes the screen is rarely the first one.

        A live run spent its whole budget inside that animation and returned having closed nothing, leaving the flower screen up for the next step to trip
        over. Nothing said so, because the answer was never looked at.
        """
        task = _Flower(walkable_after=3)
        task.water_flower()
        self.assertEqual(3, task.backs)

    def test_a_watering_that_pays_out_still_gets_off_the_screen(self):
        """A reward day adds Items Obtained to the close, on top of the animation and the flower screen, and the animation can take two presses."""
        task = _Flower(walkable_after=4)
        task.water_flower()
        self.assertEqual(4, task.backs)
        self.assertFalse([line for line in task.logged if 'did not close' in line])

    def test_a_screen_that_will_not_close_says_so(self):
        """It used to give up silently. The run then carried on believing it was standing on the walkable deck when it was not."""
        task = _Flower(walkable_after=99)
        task.water_flower()
        self.assertTrue(any('did not close' in message for message in task.logged), task.logged)

    def test_it_stops_backing_out_once_the_deck_is_up(self):
        """Escape at the walkable deck raises the leave-the-deck confirmation, which is the opposite of what the next walk needs."""
        task = _Flower(walkable_after=0)
        task.water_flower()
        self.assertEqual(0, task.backs)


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

    def test_a_press_that_did_not_take_is_pressed_once_more(self):
        task = _Drink(confirms=(False, True))
        self.assertTrue(task.make_drink())
        self.assertEqual(['Make', 'Make', 'Confirm'], task.pressed)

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

    def test_no_make_button_presses_nothing(self):
        task = _Drink(make_shown=0)
        self.assertFalse(task.make_drink())
        self.assertEqual([], task.pressed)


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

    def test_the_counter_sits_below_the_button_without_overlapping_it(self):
        """Reading the button's region for a counter finds the word Water, which carries no number and reads as unknown every time."""
        self.assertLessEqual(self.bands()['button'][3], self.bands()['counter'][1])

    def test_every_region_is_a_left_top_right_bottom_box(self):
        for name, band in self.bands().items():
            self.assertEqual(4, len(band), f'the {name} region needs four fractions')
            self.assertLess(band[0], band[2], f'the {name} region has no width')
            self.assertLess(band[1], band[3], f'the {name} region has no height')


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

    def test_the_last_station_never_walks_back(self):
        """Nothing follows it, so the walk home would be held keys spent on nothing before backing out anyway."""
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual([['s', 'd']], task.walked)

    def test_a_station_that_never_opened_re_enters_instead_of_walking_back(self):
        """An activity that did not finish leaves the character somewhere unknown, and reversing an unknown position compounds the error rather than undoing it."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False}, opens=False)
        task.crew_deck()
        self.assertEqual([['a', 'w', 'd'], ['s', 'd']], task.walked, 'the failed walk is not reversed')
        self.assertEqual(2, task.entries, 're-entering is the only way back to a known position')

    def test_a_deck_that_is_not_walkable_re_enters_instead_of_walking_back(self):
        """A scene still playing swallows movement keys, so the walk back would go nowhere and the next walk would start from the wrong place."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False}, walkable=False)
        task.crew_deck()
        self.assertEqual(2, task.entries)
        self.assertEqual([['a', 'w', 'd'], ['s', 'd']], task.walked)

    def test_nothing_is_walked_back_when_no_station_is_left_to_visit(self):
        """The second station's buff is already up, so walking home only to back out is the trip this saves."""
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': True}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual([['a', 'w', 'd']], task.walked)
        self.assertEqual(1, task.exits)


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

    def test_the_kitchen_is_retried_after_the_walk_back_from_tea_time_drifts(self):
        task = _Trips(lit={'Tea Time': False, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False}, prompts=[True, False])
        task.crew_deck()
        self.assertEqual(['Tea Time', 'Delicious Cuisine'], task.opened)
        self.assertEqual([['a', 'w', 'd'], ['a', 's', 'd'], ['s', 'd'], ['s', 'd']], task.walked)

    def test_a_second_miss_gives_up_on_that_station_only(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, prompts=[False, False])
        task.crew_deck()
        self.assertEqual(1, task.travels, 'only one retry per station')
        self.assertEqual(['Water Flower'], task.opened)
        self.assertEqual(2, task.entries, 'a station that was never reached still re-enters before the next walk')

    def test_a_fast_travel_that_fails_does_not_walk_again(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False}, config={**DECK_CONFIG, 'Water Flower': False}, prompts=[False], can_travel=False)
        task.crew_deck()
        self.assertEqual([['s', 'd']], task.walked, 'walking from wherever the map left the character would miss again')
        self.assertEqual([], task.opened)


class TestFastTravelPatterns(unittest.TestCase):
    """The Lounge header on the fast travel panel sits above entries that also start with the word Lounge."""

    LOUNGE = importlib.import_module('src.global.GlobalDailyTask').LOUNGE

    def test_lounge_matches_its_header(self):
        self.assertRegex('Lounge', self.LOUNGE)

    def test_lounge_never_matches_an_entry_inside_it(self):
        self.assertNotRegex('Lounge Display Wall', self.LOUNGE)


class TestWaterFlowerTrips(unittest.TestCase):
    """The flower is off until someone has moved the pot, and it is the one station a buff icon cannot rule out."""

    def test_the_flower_is_left_alone_while_its_setting_is_off(self):
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': True}, config={**DECK_CONFIG, 'Water Flower': False})
        task.crew_deck()
        self.assertEqual([], task.walked)
        self.assertEqual([], task.opened)

    def test_the_flower_costs_its_walk_even_with_both_buffs_up(self):
        """Watering lights no icon, so there is nothing at the entrance that could rule the trip out the way it does for the other two."""
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': True})
        task.crew_deck()
        self.assertEqual(['Water Flower'], task.opened)
        self.assertEqual([['d', 's', 'd']], task.walked)
        self.assertEqual(1, task.entries)

    def test_the_flower_is_reached_from_the_entrance_after_another_station(self):
        """Its timings were measured from the entrance, so the kitchen walk has to be undone before the flower walk starts."""
        task = _Trips(lit={'Tea Time': True, 'Delicious Cuisine': False})
        task.crew_deck()
        self.assertEqual(['Delicious Cuisine', 'Water Flower'], task.opened)
        self.assertEqual([['s', 'd'], ['a', 'w'], ['d', 's', 'd']], task.walked)
        self.assertEqual(1, task.entries)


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

    def test_the_sidebar_is_not_read_instead(self):
        """`Attempts: 3/3` is level with the reward row and further left, so leftmost alone would pick it."""
        self.assertNotEqual((3, 3), self.read(self.screen_boxes()))

    def test_the_bounties_counter_below_is_not_picked_up(self):
        """`Bounties 0/4` is on the same card and would read as "nothing collected" forever."""
        boxes = [b for b in self.screen_boxes() if '24/24' not in b.name]
        self.assertIsNone(self.read(boxes), 'reached past the reward row into the next heading')

    def test_the_other_cards_numbers_are_not_picked_up(self):
        """Phase Clash carries `4600/3800`, which is complete and would skip the flow wrongly."""
        self.assertNotEqual((4600, 3800), self.read(self.screen_boxes()))

    def test_a_missing_heading_reads_nothing(self):
        """Unknown means go and look, not assume it is done."""
        boxes = [b for b in self.screen_boxes() if 'Reward Progress' not in b.name]
        self.assertIsNone(self.read(boxes))

    def test_an_incomplete_card_is_not_skipped(self):
        boxes = [b if '24/24' not in b.name else Box(413, 292, 407, 24, name='12/24 40/112 m80/168')
                 for b in self.screen_boxes()]
        done, total = self.read(boxes)
        self.assertLess(done, total, 'a card with rewards left must not report itself complete')


class TestCounterParsing(unittest.TestCase):
    """The "n of m" shape the game uses for daily uses, reward progress and clear counts alike."""

    def parse(self, name):
        return importlib.import_module('src.global.BaseGlobalTask').first_counter(name)

    def test_a_complete_counter(self):
        self.assertEqual((24, 24), self.parse('24/24'))

    def test_the_first_of_several_merged_together(self):
        self.assertEqual((24, 24), self.parse('24/24 112/112 m168/168'))

    def test_ocr_spacing(self):
        self.assertEqual((112, 112), self.parse('112 / 112'))

    def test_text_with_no_counter_in_it(self):
        for name in ('Reward Progress-Deep Layer', 'Bounties', 'Proceed'):
            self.assertIsNone(self.parse(name), f'{name!r} holds no counter')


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

    def test_the_crew_deck_task_keeps_its_walk_timings(self):
        daily = importlib.import_module('src.global.GlobalDailyTask')
        remaining = self.strip('crew_deck')
        for key, _, _ in daily.WALK_OPTIONS:
            self.assertIn(key, remaining, f'the Crew Deck task needs {key!r} - it is how the walk is tuned')

    def test_the_crew_deck_task_keeps_its_station_toggles(self):
        """Water Flower ships off, so the task whose whole job is checking the Crew Deck has to be able to switch it on."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        remaining = self.strip('crew_deck')
        for key, _, _ in daily.STATION_TOGGLES:
            self.assertIn(key, remaining, f'the Crew Deck task needs {key!r} to switch that station on')

    def test_no_other_task_offers_the_station_toggles(self):
        """On a task that never walks the deck they would be dead knobs, which is what the stripping is for."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for key, _, _ in daily.STATION_TOGGLES:
            self.assertNotIn(key, self.strip('shopping'))

    def test_the_event_supply_task_keeps_its_banner_slots(self):
        """Which banner to open is the one thing that task cannot work out for itself."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertIn(daily.BANNER_SLOTS, self.strip('run_event_supply'))

    def test_other_flows_are_left_with_nothing_to_set(self):
        self.assertEqual({}, self.strip('shopping'))
        self.assertEqual({}, self.strip('start_loop'))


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
    height = 1080

    def __init__(self, boxes):
        self.boxes = boxes
        self.box = types.SimpleNamespace(left=None)

    def ocr(self, *args, **kwargs):
        return self.boxes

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

    def test_a_rail_with_nothing_waiting_opens_nothing(self):
        """Every category is spent, so the flow should buy nothing rather than tour all six."""
        quiet = [box for box in self.rail() if not box.name.isdigit()]
        self.assertEqual([], self.flagged(quiet))

    def test_a_badge_belongs_to_the_row_it_sits_on(self):
        """One badge must not flag a neighbour - the rows are only ~100px apart, so the tolerance has to stay under that."""
        one_badge = [box for box in self.rail() if not box.name.isdigit()]
        one_badge.append(Box(226, 376, 20, 24, name='9'))
        self.assertEqual(['Dispatch'], self.flagged(one_badge))

    def test_a_badge_left_of_the_name_is_not_its_own(self):
        """Badges sit to the right. Anything to the left is another column and not this category's count."""
        stray = [box for box in self.rail() if not box.name.isdigit()]
        stray.append(Box(40, 376, 20, 24, name='9'))
        self.assertEqual([], self.flagged(stray))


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

    def test_the_bare_purchase_pattern_is_not_reused_here(self):
        """`PURCHASE` matches the dialog's title and heading as readily as its button, which is why the flow has its own patterns."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        for text in ('Purchase Details', 'Confirm Purchase(s)', 'Purchase All'):
            self.assertTrue(daily.PURCHASE.search(text), f'{text!r} shows why PURCHASE is too loose for the Wishlist')

    def test_wishlist_buying_is_off_until_it_is_asked_for(self):
        """It is the only flow that spends anything, so a fresh install must not start buying on its own."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        keys = [key for key, method, _ in daily.FLOWS if method == 'buy_wishlist']
        self.assertEqual(['Buy Wishlist Items'], keys)
        self.assertIn('Buy Wishlist Items', daily.FLOWS_OFF_BY_DEFAULT)

    def test_every_flow_left_off_is_a_real_flow(self):
        """A renamed flow would otherwise leave a dead entry behind and quietly switch the flow back on."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        keys = {key for key, _, _ in daily.FLOWS}
        for key in daily.FLOWS_OFF_BY_DEFAULT:
            self.assertIn(key, keys, f'{key!r} is switched off by default but is not a flow')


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

    def test_the_crew_deck_is_on_out_of_the_box(self):
        """It was left off while its station dialogs were unfinished. They are filled in now, and the buffs are free, so there is nothing left to opt into."""
        daily = importlib.import_module('src.global.GlobalDailyTask')
        self.assertNotIn('Crew Deck', daily.FLOWS_OFF_BY_DEFAULT)

    def test_the_wishlist_comes_straight_after_the_free_packs(self):
        """Claim Free Packs leaves the shop open for it, which only works when nothing else runs in between."""
        order = self.order()
        self.assertEqual(order.index('Claim Free Packs') + 1, order.index('Buy Wishlist Items'))

    def test_the_loop_runs_last(self):
        """It parks the run for up to `LOOP_TIME_OUT` seconds, and everything behind it waited that out for no reason."""
        self.assertEqual('Start Loop', self.order()[-1], 'Start Loop waits out the whole in-game Loop, so nothing should be queued behind it')


# A flow table naming methods on `_Flows` rather than real ones, so the runner can be exercised without any of the navigation the real flows do.
ISOLATION_FLOWS = (
    ('One', 'one', ''),
    ('Two', 'two', ''),
    ('Three', 'three', ''),
)


class _Flows:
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

    def test_a_daily_toggle_does_not_show_through(self):
        """Claim Free Packs stays in the shop when Buy Wishlist Items is on, which a flow run on its own must not do."""
        self.assertIsNone(self.shared()[1].get('Buy Wishlist Items'))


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

    def test_a_switched_off_flow_reads_disabled(self):
        task = _Flows(off=('Two',))
        self.run_flows(task)
        self.assertEqual('Disabled', task.info['Two'])

    def test_the_summary_counts_how_the_flows_ended(self):
        task = _Flows(raises={'Two': Exception('boom')}, stops={'Three': ['nothing to run']})
        self.run_flows(task)
        self.assertEqual('1 done, 1 ended early, 1 failed', task.info['Summary'])

    def test_a_clean_flow_reads_done_with_its_time(self):
        task = _Flows()
        self.run_flows(task)
        self.assertRegex(task.info['One'], r'^Done in \d\d:\d\d$')

    def test_a_flow_that_raises_reads_failed_with_the_error(self):
        task = _Flows(raises={'Two': Exception('boom')})
        self.run_flows(task)
        self.assertTrue(task.info['Two'].startswith('Failed in '), task.info['Two'])
        self.assertIn('Boom.', task.info['Two'])

    def test_a_stopped_flow_ended_early_with_every_reason(self):
        """Event Supply stops once per banner slot, and the second slot's reason should not wipe out the first's."""
        task = _Flows(stops={'One': ['No event banner in slot 1, skipping.', 'no event tickets left']})
        self.run_flows(task)
        self.assertRegex(task.info['One'], r'^Ended early in \d\d:\d\d: No event banner in slot 1, skipping\. No event tickets left\.$')

    def test_notify_lines_ride_along_with_done(self):
        task = _Flows(notes={'One': ['Water Flower: watered.']})
        self.run_flows(task)
        self.assertRegex(task.info['One'], r'^Done in \d\d:\d\d: Water Flower: watered\.$')

    def test_a_repeated_line_shows_once(self):
        task = _Flows(notes={'One': ['Tea Time: done.', 'Tea Time: done.']})
        self.run_flows(task)
        self.assertEqual(1, task.info['One'].count('Tea Time'))

    def test_the_runs_closing_line_lands_on_no_flow(self):
        task = _Flows(raises={'Three': Exception('boom')})
        self.run_flows(task)
        self.assertFalse(any('Test run' in task.info[key] for key in ('One', 'Two', 'Three')))
        self.assertIsNone(task.flow_lines, 'lines logged after the last flow would otherwise still be collected')

    def test_a_stop_request_marks_the_running_flow_stopped(self):
        """Pressing Stop ends the run, and the flow it interrupted should not be left reading Running forever."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        task = _Flows(raises={'One': base.STOP_THE_RUN[0]('stopped')})
        with self.assertRaises(base.STOP_THE_RUN[0]):
            self.run_flows(task)
        self.assertTrue(task.info['One'].startswith('Stopped in '), task.info['One'])
        self.assertEqual('Waiting', task.info['Two'])

    def test_a_lost_capture_reads_failed_with_its_reason(self):
        """The game window going away ends the run too, but the user did not press Stop, so the row should not say they did."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        task = _Flows(raises={'One': base.CaptureException('the game window is gone')})
        with self.assertRaises(base.CaptureException):
            self.run_flows(task)
        self.assertRegex(task.info['One'], r'^Failed in \d\d:\d\d\nThe game window is gone\.$')

    def test_an_error_with_no_message_still_says_what_it_was(self):
        task = _Flows(raises={'Two': KeyError()})
        self.run_flows(task)
        self.assertRegex(task.info['Two'], r'^Failed in \d\d:\d\d\nKeyError\.$')


class TestClock(unittest.TestCase):
    """Flow and run times read like the header's own clock."""

    def test_it_reads_like_the_header(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        self.assertEqual('01:05', base.clock(65))
        self.assertEqual('1:02:05', base.clock(3725))
        self.assertEqual('00:00', base.clock(-1))


class TestInfoOverrides(unittest.TestCase):
    """`BaseGlobalTask`'s own `log_info` and `info_set`, run on a bare instance with the framework's versions patched out."""

    def bare(self):
        base = importlib.import_module('src.global.BaseGlobalTask')
        return object.__new__(base.BaseGlobalTask)

    def test_current_task_is_not_drawn(self):
        """It shows a method name, and the flow's Running row already says the same thing in English."""
        task = self.bare()
        with mock.patch.object(BaseTask, 'info_set') as framework:
            task.info_set('current_task', 'run_event_supply')
            task.info_set('Log', 'hello')
        framework.assert_called_once_with('Log', 'hello')

    def test_a_notify_line_during_a_flow_is_kept(self):
        task = self.bare()
        task.flow_lines = []
        with mock.patch.object(BaseTask, 'notification') as framework:
            task.notification('Water Flower: watered.', tray=True)
        framework.assert_called_once_with('Water Flower: watered.', tray=True)
        self.assertEqual(['Water Flower: watered.'], task.flow_lines)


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

    def test_a_task_that_never_started_gets_no_time(self):
        task = self.bare(started=0)
        with mock.patch.object(BaseTask, 'disable'):
            task.disable()
        self.assertNotIn('Time Elapsed', task.info)

    def test_a_second_disable_does_not_restamp(self):
        """The executor disables a task again once it is already off, and the time should stay the one taken when it stopped."""
        task = self.bare(enabled=False, started=time.time() - 65)
        with mock.patch.object(BaseTask, 'disable'):
            task.disable()
        self.assertNotIn('Time Elapsed', task.info)

    def test_clearing_the_table_forgets_the_last_start(self):
        """Otherwise a task queued and stopped before it ran would stamp the last run's start."""
        task = self.bare(started=time.time() - 65)
        with mock.patch.object(BaseTask, 'info_clear'):
            task.info_clear()
        self.assertEqual(0, task.start_time)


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
    """The flow rows carry a sentence or three, and the framework fixes every row at one height and titles columns that need no title."""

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

    def test_the_column_titles_are_hidden(self):
        detail = self.patched()()
        detail._fill_info()
        self.assertTrue(detail.info_table.horizontalHeader().isHidden())

    def test_a_wrapped_row_grows_and_a_short_one_keeps_the_framework_height(self):
        detail = self.patched()()
        detail.rows = [('Log', 'Global Daily complete.'), ('Crew Deck', 'Done in 03:05. ' + 'Tea Time: already done today, skipping it. ' * 6)]
        detail._fill_info()
        self.assertEqual(40, detail.info_table.rowHeight(0))
        self.assertGreater(detail.info_table.rowHeight(1), 40)

    def test_a_framework_that_renamed_fill_info_still_starts(self):
        """The patch is a nicety, so a framework update that moves `_fill_info` should cost the tidy table, not the app."""
        info_table = importlib.import_module('src.info_table')
        with mock.patch('ok.ui.qt.tasks.tasks_page.TaskDetail', type('Moved', (), {})):
            info_table.apply()

    def test_apply_twice_wraps_once(self):
        info_table = importlib.import_module('src.info_table')
        detail = self.patched()
        fill = detail._fill_info
        info_table.patch(detail)
        self.assertIs(fill, detail._fill_info)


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

    def test_the_failure_is_reported(self):
        """Silently carrying on would leave the run looking like a clean one that simply claimed nothing."""
        task = _Flows(raises={'Two': Exception('could not reach the home screen')})
        self.run_flows(task)
        self.assertTrue(any('Two' in message for message in task.errors), f'nothing in {task.errors} names the flow that failed')

    def test_the_screen_is_recovered_before_the_next_flow(self):
        """The failed flow left the screen wherever it stopped, and the next one starts from the home screen."""
        task = _Flows(raises={'One': Exception('could not reach the home screen')})
        self.run_flows(task)
        self.assertEqual(1, task.recovered)

    def test_a_screen_that_is_already_home_is_left_alone(self):
        """A flow can raise with the home screen up - one dropped OCR word does it - and pressing the home button there costs two clicks and their sleeps."""
        task = _Flows(raises={'One': Exception('could not find the Shop')}, at_home=True)
        self.run_flows(task)
        self.assertEqual(0, task.recovered)

    def test_the_finish_message_names_the_flows_that_stopped_early(self):
        """A run that says it is complete when two of its flows never happened is the report that hid this in the first place."""
        task = _Flows(raises={'One': Exception('boom'), 'Three': Exception('boom')})
        self.run_flows(task)
        self.assertIn('One', task.logged[-1])
        self.assertIn('Three', task.logged[-1])
        self.assertNotIn('Two', task.logged[-1])

    def test_a_clean_run_says_only_that_it_finished(self):
        task = _Flows()
        self.run_flows(task)
        self.assertEqual(['Test run complete.'], task.logged)
        self.assertEqual([], task.errors)

    def test_a_flow_that_is_switched_off_is_still_skipped(self):
        task = _Flows(off=('Two',))
        self.run_flows(task)
        self.assertEqual(['One', 'Three'], task.ran)

    def test_a_run_whose_last_flow_parked_is_brought_home(self):
        """A flow may park on a shared screen so the next one can start from it, and the last flow has no next one to hand it to."""
        task = _Flows(parks=('Three',))
        self.run_flows(task)
        self.assertEqual(1, task.recovered, 'a run that ends on a parked screen should still finish at home')

    def test_a_run_where_nothing_parked_is_left_alone(self):
        """Every ordinary ending already went home, so this must not cost a second trip - nor a look at the screen to find that out."""
        task = _Flows()
        self.run_flows(task)
        self.assertEqual(0, task.recovered)

    def test_a_park_is_cleared_by_the_flow_that_goes_home_after_it(self):
        """Otherwise a park early in a run would send it home again at the end, having long since left that screen."""
        task = _Flows(parks=('One',), homes=('Two',))
        self.run_flows(task)
        self.assertEqual(1, task.recovered, 'only the flow that went home should have done so')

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


class _Stopping:
    """A stand-in for the task, recording how a flow's early exit left the screen."""

    stop_flow = BaseGlobalTask.stop_flow

    def __init__(self):
        self.logged = []
        self.dumped = []
        self.parked = False
        self.went_home = 0

    def log_info(self, message, notify=False):
        self.logged.append(message)

    def dump_screen(self, label):
        self.dumped.append(label)

    def go_home(self):
        self.went_home += 1


class TestStopFlow(unittest.TestCase):
    """The two endings a flow has short of finishing - something was not found, and there was nothing to do - want the same three steps.

    Where the screen is left is the part that differs: an exit that read the game correctly can leave it on a screen the next flow wants.
    """

    def test_it_says_why_and_goes_home(self):
        stopping = _Stopping()
        self.assertFalse(stopping.stop_flow('Nothing to collect.'))
        self.assertEqual(['Nothing to collect.'], stopping.logged)
        self.assertEqual(1, stopping.went_home)

    def test_only_an_unexpected_screen_is_kept(self):
        """An early exit that read the game correctly has nothing worth saving, and a frame per skipped flow buries the ones that matter."""
        quiet = _Stopping()
        quiet.stop_flow('Nothing to collect.')
        self.assertEqual([], quiet.dumped)
        unexpected = _Stopping()
        unexpected.stop_flow('Found no card to open.', dump='no_card')
        self.assertEqual(['no_card'], unexpected.dumped)

    def test_a_parked_exit_leaves_the_screen_where_it_is(self):
        """Only safe where every flow behind it can start from that screen, which is why it is asked for rather than assumed."""
        stopping = _Stopping()
        self.assertFalse(stopping.stop_flow('Nothing to collect.', home=False))
        self.assertEqual(0, stopping.went_home)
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

    def test_the_card_and_its_button_are_told_apart_from_extreme_peak(self):
        """Extreme Peak sits directly below with an identical Proceed, so the button is only safe to reach through the card's name."""
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        base = importlib.import_module('src.global.BaseGlobalTask')
        self.assertTrue(weekly.PEAK_VALUE.search('Peak Value Assessment'))
        self.assertIsNone(weekly.PEAK_VALUE.search('Extreme Peak'), 'the card pattern also matches the card below it')
        self.assertTrue(base.PROCEED.search('Proceed'))

    def test_a_popup_that_opens_itself_needs_no_button(self):
        screen = _PeakValue(opens_itself=True)
        self.assertTrue(screen.open_periodic_returns())
        self.assertEqual(0, screen.button_presses)

    def test_a_popup_that_stays_shut_is_opened_from_the_button(self):
        """Once the weekly auto-open has been used and dismissed it does not happen again, so the rewards are only reachable this way."""
        screen = _PeakValue(opens_itself=False)
        self.assertTrue(screen.open_periodic_returns())
        self.assertEqual(1, screen.button_presses)

    def test_no_popup_and_no_button_gives_up(self):
        """Rather than pressing on to a Claim All that is not there."""
        screen = _PeakValue(opens_itself=False, has_button=False)
        self.assertFalse(screen.open_periodic_returns())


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


class TestPeakValueFlow(unittest.TestCase):
    """Where the flow leaves the screen, as opposed to how it reaches the rewards."""

    def test_a_finished_week_stays_on_the_rail(self):
        """`35/35` means the rewards are in, and the rail is still up behind the card that said so."""
        screen = _PeakValueFlow(rewards=(35, 35))
        self.assertFalse(screen.claim_peak_value())
        self.assertEqual(['mode'], screen.actions)
        self.assertTrue(screen.parked)

    def test_rewards_waiting_are_claimed_and_the_run_goes_home(self):
        screen = _PeakValueFlow(rewards=(0, 35))
        screen.claim_peak_value()
        self.assertEqual(['mode', 'proceed', 'returns', 'claim all'], screen.actions)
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
    """Boss Fight spends its attempts through Auto Mode, so nothing here fights anything by hand.

    The rail entry and the card header say different things, which is what decides how the mode gets named on that screen.
    """

    def test_the_rail_entry_is_what_names_the_card(self):
        """The card header reads `Standard Battle`, so the rail entry is the only text identifying this mode on that screen."""
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        self.assertTrue(weekly.BOSS_FIGHT.search('Boss Fight'))
        self.assertIsNone(weekly.BOSS_FIGHT.search('Standard Battle'), 'the card header is not the rail entry')

    def test_attempts_already_spent_stops_before_opening_the_mode(self):
        """`Attempts: 3/3` means the week is done, and going in anyway would spend nothing but time."""
        screen = _BossFight(attempts=(3, 3))
        self.assertFalse(screen.boss_fight())
        self.assertNotIn('proceed', screen.actions)
        self.assertIn('3/3', screen.stopped)

    def test_a_spent_week_stays_on_the_rail_for_the_flow_behind_it(self):
        """Peak Value is on the same rail, so going home here walked the whole navigation back to a screen that never left."""
        screen = _BossFight(attempts=(3, 3))
        screen.boss_fight()
        self.assertTrue(screen.parked, 'the rail is still up, and the next weekly flow enters through it')

    def test_attempts_remaining_hand_over_to_auto_mode(self):
        weekly = importlib.import_module('src.global.GlobalWeeklyTask')
        screen = _BossFight(attempts=(0, 3))
        screen.boss_fight()
        self.assertEqual(['mode', 'proceed', ('auto battles', weekly.BOSS_BATTLE_TIME_OUT)], screen.actions)
        self.assertTrue(screen.went_home)

    def test_an_unreadable_counter_says_so_and_goes_on_to_look(self):
        """A failed read is not a finished week, so it is reported as a read that failed and the flow carries on rather than claiming there is nothing to do."""
        screen = _BossFight(attempts=None)
        screen.boss_fight()
        self.assertIsNone(screen.stopped)
        self.assertIn('proceed', screen.actions)
        self.assertTrue(screen.logged)
        self.assertTrue(screen.dumped)

    def test_no_card_stops_before_auto_mode(self):
        screen = _BossFight(has_card_button=False)
        self.assertFalse(screen.boss_fight())
        self.assertTrue(all(action != 'auto battles' for action, *_ in screen.actions if isinstance(action, str)))
        self.assertTrue(screen.dumped)

    def test_auto_battles_that_do_not_run_stop_the_flow(self):
        """Otherwise a run that spent nothing would be reported as a finished one."""
        screen = _BossFight(battles=False)
        self.assertFalse(screen.boss_fight())
        self.assertIsNotNone(screen.stopped)
        self.assertTrue(screen.dumped)


class _AutoBattles:
    """A stand-in for the base task, scripted with how far the Auto Mode dialog gets.

    Records what each wait was asked for as well as that it happened, because which wait gets the battle budget is the whole point of the helper.
    """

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
    """The Auto Mode dialog, shared by the event Supply stages and Boss Fight.

    The battles play out in real time, so the helper has to sit through them. `wait_pop_up` cannot do that: it gives each look `POP_UP_CHECK_TIME_OUT`
    seconds and stops at the first that finds nothing, so a long budget handed to it is spent in about two seconds and the caller walks into a live fight.
    """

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

    def test_the_battle_budget_goes_to_the_poll_and_not_the_overlay_wait(self):
        """`wait_pop_up` caps each look at two seconds and stops at the first empty one, so a run of battles handed to it is not waited for at all."""
        base = importlib.import_module('src.global.BaseGlobalTask')
        screen = _AutoBattles()
        screen.run_auto_battles(300)
        self.assertEqual(300, screen.poll_time_out)
        self.assertLess(screen.pop_up_time_out, 300)
        self.assertGreater(screen.pop_up_time_out, base.POP_UP_CHECK_TIME_OUT)

    def test_battles_that_never_finish_do_not_clear_overlays(self):
        """There is nothing to clear, and saying so is what keeps the caller from reporting a run it never made."""
        screen = _AutoBattles(battles_end=False)
        self.assertFalse(screen.run_auto_battles(300))
        self.assertNotIn('overlays', screen.actions)
        self.assertTrue(screen.logged)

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

    def test_single_flow_tasks_are_registered(self):
        """A task that is not in the task list never appears as a button."""
        import src.region as region

        registered = {class_name for module_path, class_name in region.GLOBAL_TASKS if 'VerifyTasks' in module_path}
        verify = importlib.import_module('src.global.VerifyTasks')
        expected = {name for name, value in vars(verify).items()
                    if isinstance(value, type) and getattr(value, 'flow', None) and not name.startswith('_')}
        self.assertEqual(expected, registered)


if __name__ == '__main__':
    unittest.main()
