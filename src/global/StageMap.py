"""Read a part's stage map and play a stage off it, for the event tasks.

Run Event Supply and Clear Event Story both work a map of stage labels, so what reads and plays one lives here under both.
Stage labels are judged by their pixels, since two stages can read as the same text.
"""

import re
import time
from typing import NamedTuple

import numpy as np
from ok import Box
from ok import find_boxes_by_name

from src.core.BaseGfTask import map_re

from .BaseGlobalTask import AUTO
from .BaseGlobalTask import BaseGlobalTask
from .BaseGlobalTask import CONFIRM
from .BaseGlobalTask import CONFIRM_BUTTON
from .BaseGlobalTask import DO_NOT_REMIND
from .BaseGlobalTask import PAGE_DRAW_PAUSE
from .BaseGlobalTask import POP_UPS
from .BaseGlobalTask import PRESS_ATTEMPTS
from .BaseGlobalTask import TAB_BADGE_COLOUR

# The map's own title, top centre, naming the tab that is open. This is what says the Supply map came up:
# the strip along the bottom carries both words whichever tab is showing, and the stage codes are the
# event's own, so neither says which of the two maps is being read.
MAP_TITLE_BAND = (0.30, 0.03, 0.70, 0.14)
# A stage label that OCR broke apart, known by the event's letters and the dash that keeps its first piece. Iliad's labels glitch as they draw, and
# live reads of its Supply map came back with KF-1-5 as "KF-" + "5" on every look and KF-1-4 as "KF-1-" on half of them.
STAGE_PIECE = re.compile(r'^[A-Z]{1,2}-')
# How far apart across two label positions must be to count as two stages, as a fraction of frame width. Stages are 0.24 apart, so this cannot
# merge or re-pick neighbours.
STAGE_STEP = 0.1
EVENT_BATTLE_TIME_OUT = 900
# The strip a part's stage nodes are drawn in. It starts under the part's name and stops above the tab strip, and takes in the side stages that sit
# above and below the main line.
TREE_BAND = (0.0, 0.27, 1.0, 0.70)
# The bottom row of an Android map ends lower. `AZ-1-3` read y 712 to 761 of 1080, past the 756 where the PC strip stops.
ANDROID_TREE_BAND = (0.0, 0.27, 1.0, 0.73)
# A label this close to the left edge is cut off by it, and pressing what is left of it lands on the back button's column.
EDGE_MARGIN = 0.03
# Two reads this close in height, and within `STAGE_STEP` across, are one label. The rows of a map are 0.15 apart.
STAGE_ROW = 0.05
# The check mark of a cleared stage: its top and bottom from the label's vertical centre, its width, and where it starts from the label's left and right
# edges. The right edge holds for a longer code such as `KA-1-10`, where the mark sat 4 to 7 pixels right of every whole label. The left one still serves a
# label that OCR cut short. Everything between is looked at too: a box both early (by 30 pixels) and cut short read 0.02 at the edges, 0.22 between.
CHECK_ROWS = (-0.043, -0.013)
CHECK_WIDTH = 0.016
CHECK_FROM_LEFT = 0.047
CHECK_FROM_RIGHT = -0.005
# The check is the game's orange. It covered 0.23 of the region on every cleared stage and 0.000 on every uncleared or locked one.
CHECK_COLOUR = TAB_BADGE_COLOUR
CHECK_MIN = 0.1
# Unbound Peacebringer draws its check in white instead, seen on an emulator only. Where that sits: left and right from the label's right edge, top
# and bottom from its vertical centre. White filled 0.145 of it on the cleared stage and at most 0.093 on every other event's stages. A bright
# background showing through filled 0.396 or more, which is what the upper limit keeps out.
ANDROID_WHITE_CHECK = (0.014, -0.062, 0.038, -0.030)
WHITE_CHECK_COLOUR = {'r': (225, 255), 'g': (225, 255), 'b': (225, 255)}
WHITE_CHECK_RANGE = (0.12, 0.25)
# A locked stage's label is dimmed. The 95th percentile of its brightness read 87 to 89, against 228 on an unlocked one.
LOCKED_BELOW = 160
# The skip button of a dialogue, top right. A story dialogue also has `Skip All`, which the lookahead keeps out, and OCR reads the whole bar as one
# box, such as `CAutoI Skip Skip All` or `C Auto Skip`.
SKIP_ONE = re.compile(r'Skip(?!\s*All)', re.I)
SKIP_CORNER = (0.6, 0.0, 1.0, 0.08)
# Deploy screen, then the two screens that close a battle.
COMBAT_START = re.compile(r'Combat\s*Start', re.I)
COMPLETED = re.compile(r'^(?:Mission\s*)?Completed$', re.I)
OBJECTIVES = re.compile(r'Mission\s*Objectives', re.I)
# What a stage panel's button reads. A locked stage's panel has neither, so it is never pressed.
STAGE_BUTTON = re.compile(r'^(?:View|Challenge)$', re.I)
# Says a stage's panel is up: its button, or the message a locked one has instead. So a press opened something that Esc closes, not left the map.
STAGE_PANEL = re.compile(STAGE_BUTTON.pattern + r'|preceding\s*stage', re.I)
BOTTOM_RIGHT = (0.75, 0.85, 1.0, 1.0)
# The stage map's own title, which is all the two maps share.
MAP_TITLE = re.compile(r'^(?:Story|Supply)$', re.I)
# Where a click closes the first Mission Completed screen, clear of its squad list.
COMPLETED_CLICK = (0.5, 0.93)
# Where a tap moves on a line spoken mid-mission, which has no `Skip`. Sky on both maps, above the side stages and clear of the corner buttons.
TAP_SPOT = (0.5, 0.2)
# A fight is told by its turn counter, top left. A line spoken mid-mission hides it along with the rest of the battle screen.
BATTLE_TURN = re.compile(r'\d+\s*/\s*\d+\s*Turn|^Turn$', re.I)
TURN_BAND = (0.0, 0.08, 0.2, 0.15)
# The battle screen's auto toggle, the loop arrows second from the left at top right. It is orange while on. The range takes in the dimmed
# orange of an attack animation, which read about (128, 100, 30).
AUTO_TOGGLE = (0.867, 0.026, 0.892, 0.059)
# The Android toolbar is spaced wider, which puts the arrows at pixels 1609 to 1651 of 1920, left of the PC range.
ANDROID_AUTO_TOGGLE = (0.838, 0.037, 0.860, 0.069)
AUTO_ON_COLOUR = {'r': (90, 255), 'g': (60, 200), 'b': (0, 70)}
AUTO_ON_MIN = 0.1
# The Android button is see through, so a bright sky lifts its blue to 90. `r` starts higher to keep dim brown ground out, the lit icon reading 203 and up.
ANDROID_AUTO_ON_COLOUR = {'r': (150, 255), 'g': (100, 200), 'b': (0, 120)}
# A tutorial popup, such as `Special Perspective` in a first battle, closes only from the X at top right, which OCR cannot read. The X is its
# centre, at this height and width, with arms `CROSS_ARM` of the frame height long. On the popup the X's darkest point read 200 and the brightest
# point beside it 51. Across the other kept story screens the first peaked at 119, and there the second read 164.
CLOSE_CROSS = (0.969, 0.0454)
CROSS_ARM = 0.01
CROSS_LIT = 150
CROSS_DARK = 100
# The stage's name in the panel header, under its recommended level. It tells stages apart where their map labels read alike.
STAGE_TITLE_BAND = (0.74, 0.095, 1.0, 0.16)
# The Android header is larger. `Bloody Return` read x 0.689 to 0.848 and y 0.132 to 0.186, under a level line ending at 0.131.
ANDROID_STAGE_TITLE_BAND = (0.67, 0.13, 1.0, 0.195)
# How much frame an Android label needs to its right for its check mark to show. The mark ends 0.013 past `AA-1-7`, and a cut off `AA-1-10` ran to 0.999.
ANDROID_CHECK_PAST = 0.03
# How many looks in a row may show the bare map, with nothing played yet, before the panel is taken to have closed on a lost press.
MAP_LOST_LOOKS = 10
# How many stages one pass over a map plays at most. Part 1 has 24 along its main line alone.
STAGE_LIMIT = 60
# What `play_unplayed` hands back for a stage that turned out to be cleared already, its panel still open.
ALREADY_CLEARED = object()


class Played(NamedTuple):
    """How one stage went."""

    # True when it had a battle, which is what can change the star count.
    fought: bool
    # The stage's name off its panel, or an empty string when it could not be read.
    title: str


def within(boxes, width, height, region, pattern):
    """Find text in one part of the frame.

    Args:
        boxes: One OCR read of the whole frame.
        width: Frame width in pixels.
        height: Frame height in pixels.
        region: (left, top, right, bottom) as fractions of the frame, tested against each box's centre.
        pattern: Pattern, or list of patterns, to match.

    Returns:
        The first matching Box whose centre is inside, or None.
    """
    left, top, right, bottom = region
    for box in find_boxes_by_name(boxes, pattern):
        if left <= (box.x + box.width / 2) / width <= right and top <= (box.y + box.height / 2) / height <= bottom:
            return box
    return None


def skip_button(box):
    """Narrow a read of the dialogue bar down to its `Skip` word, so the click does not land on `Auto` beside it.

    Args:
        box: An OCR Box whose text `SKIP_ONE` matches.

    Returns:
        A Box over that word, placed by how far along the text it starts.
    """
    match = SKIP_ONE.search(box.name)
    per_char = box.width / len(box.name)
    return Box(int(box.x + per_char * match.start()), box.y, int(per_char * len(match.group())), box.height, name=match.group())


def close_cross(frame):
    """Whether a popup's close X is showing at top right.

    Args:
        frame: The game frame as a BGR array.

    Returns:
        True when the centre and the four arms of an X are bright and the gaps between the arms are dark.
    """
    height, width = frame.shape[:2]
    x, y, arm = CLOSE_CROSS[0] * width, CLOSE_CROSS[1] * height, CROSS_ARM * height
    cross = [frame[int(y + down * arm), int(x + right * arm)] for right, down in ((0, 0), (-1, -1), (1, -1), (-1, 1), (1, 1))]
    gaps = [frame[int(y + down * arm), int(x + right * arm)] for right, down in ((-1, 0), (1, 0), (0, -1), (0, 1))]
    return bool(min(pixel.min() for pixel in cross) >= CROSS_LIT and max(pixel.max() for pixel in gaps) <= CROSS_DARK)


def stage_action(boxes, width, height):
    """Decide what to do with the screen showing while a stage is being played.

    No order of dialogue and battle is assumed, so each look is judged on its own.

    Args:
        boxes: One OCR read of the whole frame.
        width: Frame width in pixels.
        height: Frame height in pixels.

    Returns:
        An (action, Box) pair. The action is `skip`, `remind`, `combat`, `confirm`, `completed`, `popup`, `battle`, `press`, `map` or `wait`, and the
        Box is what to click for it, or None where there is nothing to.
    """
    def find(pattern, region=(0.0, 0.0, 1.0, 1.0)):
        """The first box in `region` that reads as `pattern`, or None."""
        return within(boxes, width, height, region, pattern)

    if found := find(SKIP_ONE, SKIP_CORNER):
        return 'skip', skip_button(found)
    if (found := find(DO_NOT_REMIND)) and find(CONFIRM):
        return 'remind', found
    if found := find(COMBAT_START):
        return 'combat', found
    panel = find(STAGE_PANEL, BOTTOM_RIGHT)
    confirm = find(CONFIRM_BUTTON, BOTTOM_RIGHT)
    if confirm and not panel and find(OBJECTIVES):
        return 'confirm', confirm
    if found := find(COMPLETED):
        return 'completed', found
    if found := find(POP_UPS):
        return 'popup', found
    if found := find(BATTLE_TURN, TURN_BAND):
        return 'battle', found
    if panel:
        # A locked stage's panel has its message and no button.
        button = find(STAGE_BUTTON, BOTTOM_RIGHT)
        return ('press', button) if button else ('wait', None)
    if found := find(MAP_TITLE, MAP_TITLE_BAND):
        return 'map', found
    return 'wait', None


class StageMap(BaseGlobalTask):
    """A Global task that can read an event's stage map and play its stages."""

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Reading the stage map

    def stage_labels(self):
        """Read the stage labels showing on an event's stage map.

        The map is read twice, the whole frame and the strip alone, and the two are merged. Each loses labels the other keeps: the strip ran the stars
        into the codes and dropped a lit side stage, and the whole frame read `KA-1-5` as a bare `KA`.

        Returns:
            The label Boxes, left to right. One that OCR broke apart counts from its first piece.
        """
        band = self.box_of_screen(*self.pick(TREE_BAND, ANDROID_TREE_BAND))
        labels = []
        for read in (self.find_boxes(self.ocr(), boundary=band), self.ocr(box=band)):
            for box in find_boxes_by_name(read, [map_re, STAGE_PIECE]):
                seen = any(abs(box.x - other.x) < self.width * STAGE_STEP and abs(box.y - other.y) < self.height * STAGE_ROW for other in labels)
                if not seen and box.x > self.width * EDGE_MARGIN:
                    labels.append(box)
        return sorted(labels, key=lambda box: box.x)

    def is_cleared(self, label):
        """Whether a stage carries the check mark.

        Args:
            label: The stage's label Box, from `stage_labels`.

        Returns:
            True when the check is beside it, in orange or in white.
        """
        if self.has_white_check(label):
            return True
        top, bottom = CHECK_ROWS
        y = int(label.y + label.height / 2 + self.height * top)
        width, height = int(self.width * CHECK_WIDTH), int(self.height * (bottom - top))
        low, high = sorted((label.x + self.width * CHECK_FROM_LEFT, label.x + label.width + self.width * CHECK_FROM_RIGHT))
        # Half a window apart, so a mark between two windows still fills enough of one.
        starts = range(int(low), int(high) + width, width // 2)
        return any(self.calculate_color_percentage(CHECK_COLOUR, Box(x, y, width, height)) >= CHECK_MIN for x in starts)

    def has_white_check(self, label):
        """Whether a stage carries the white check mark some events use, which has only been measured on an emulator.

        Args:
            label: The stage's label Box, from `stage_labels`.

        Returns:
            True when the white check is beside it. Always False on the PC client.
        """
        if not self.is_adb():
            return False
        left, top, right, bottom = ANDROID_WHITE_CHECK
        edge, middle = label.x + label.width, label.y + label.height / 2
        region = Box(x=int(edge + self.width * left), y=int(middle + self.height * top), to_x=int(edge + self.width * right), to_y=int(middle + self.height * bottom))
        low, high = WHITE_CHECK_RANGE
        return region.x + region.width <= self.width and low <= self.calculate_color_percentage(WHITE_CHECK_COLOUR, region) <= high

    def is_locked(self, label):
        """Whether a stage cannot be opened yet.

        Args:
            label: The stage's label Box, from `stage_labels`.

        Returns:
            True when its text is dimmed.
        """
        patch = label.crop_frame(self.frame)
        return bool(np.percentile(patch.max(axis=2), 95) < LOCKED_BELOW)

    def open_stage_in_view(self, labels=None):
        """Find a stage on screen that can be played and has not been.

        A label whose check mark would fall off the right edge is left for the next step of the walk, where all of it shows.

        Args:
            labels: The stage labels on screen when already read, from `stage_labels`. None reads them here.

        Returns:
            The leftmost such label Box, or None.
        """
        def mark_end(label):
            return self.pick(label.x + self.width * (CHECK_FROM_LEFT + CHECK_WIDTH), label.x + label.width + self.width * ANDROID_CHECK_PAST)

        if labels is None:
            labels = self.stage_labels()
        return next((label for label in labels if mark_end(label) < self.width and not self.is_cleared(label) and not self.is_locked(label)), None)

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Playing a stage

    def play_stage(self):
        """Play the stage whose panel is open, until its map is back.

        A fight has its auto toggle turned on when it is off. A line spoken mid-mission has no `Skip`, so once the stage has been pressed a
        screen with nothing recognised is tapped at `TAP_SPOT`.

        Returns:
            A `Played`, or None when the stage did not get back to its map.
        """
        title, fought, played = '', False, False
        # A reminder is only confirmed when skipping raised it. Any other one, such as an offer to buy tickets, is left alone.
        presses, maps, skipped = 0, 0, False
        # Looks in a row at a fight with auto off. One look can catch the toggle mid-change, and pressing it then would turn it off.
        unlit = 0
        deadline = time.time() + EVENT_BATTLE_TIME_OUT
        while time.time() < deadline:
            self.next_frame()
            boxes = self.ocr()
            action, box = stage_action(boxes, self.width, self.height)
            # Art behind the title can spoil the whole-frame read of it (Iliad Part 2 read `Sto`), where a read of the title strip alone holds.
            if action == 'wait' and presses and self.ocr(box=self.box_of_screen(*MAP_TITLE_BAND), match=MAP_TITLE):
                action = 'map'
            maps = maps + 1 if action == 'map' else 0
            if action == 'press' and played:
                # A panel once the stage has run is the next one's. Pressing it would play a stage nobody checked.
                self.back()
                return Played(fought, title)
            if action == 'press':
                if presses >= PRESS_ATTEMPTS:
                    self.log_info('the stage panel stayed up, so the stage would not start')
                    return None
                title = title or self.read_title(boxes)
                presses += 1
                self.click(box, after_sleep=3)
            elif action in ('skip', 'combat', 'confirm'):
                played, skipped = True, action == 'skip'
                fought = fought or action == 'combat'
                self.click(box, after_sleep=2 if action == 'skip' else 3)
            elif action == 'popup':
                # Not proof the stage ran, since a refused press can raise one too.
                skipped = False
                self.click(box, after_sleep=2)
            elif action == 'wait' and close_cross(self.frame):
                self.log_info('closing a popup from its X')
                self.click_relative(*CLOSE_CROSS, after_sleep=2)
            elif action == 'battle':
                played, skipped, fought = True, False, True
                toggle = self.pick(AUTO_TOGGLE, ANDROID_AUTO_TOGGLE)
                orange = self.pick(AUTO_ON_COLOUR, ANDROID_AUTO_ON_COLOUR)
                lit = self.calculate_color_percentage(orange, self.box_of_screen(*toggle)) >= AUTO_ON_MIN
                unlit = 0 if lit else unlit + 1
                if unlit >= 2:
                    self.log_info('auto is off in this battle, turning it on')
                    self.click_relative((toggle[0] + toggle[2]) / 2, (toggle[1] + toggle[3]) / 2, after_sleep=2)
                    unlit = 0
                else:
                    self.sleep(2)
            elif action == 'completed':
                played, skipped = True, False
                self.click_relative(*COMPLETED_CLICK, after_sleep=2)
            elif action == 'remind' and skipped:
                self.click(box, after_sleep=0.2)
                self.click(self.find_boxes(boxes, match=CONFIRM), after_sleep=2)
            elif maps >= 2 and played:
                return Played(fought, title)
            elif maps >= MAP_LOST_LOOKS:
                self.log_info('the stage panel closed without the stage running')
                return None
            elif action == 'wait' and presses and not self.find_boxes(boxes, match=STAGE_PANEL):
                self.click_relative(*TAP_SPOT, after_sleep=2)
            else:
                self.sleep(2)
        self.log_info(f'the stage did not get back to its map within {EVENT_BATTLE_TIME_OUT}s')
        return None

    def read_title(self, boxes=None):
        """Read a stage's name off its open panel.

        Args:
            boxes: One OCR read of the whole frame. None reads just the header, which is quicker.

        Returns:
            The name, or an empty string when none was read.
        """
        band = self.box_of_screen(*self.pick(STAGE_TITLE_BAND, ANDROID_STAGE_TITLE_BAND))
        found = self.ocr(box=band) if boxes is None else self.find_boxes(boxes, boundary=band)
        return ' '.join(box.name for box in found)

    def open_panel(self, label, pause=PAGE_DRAW_PAUSE):
        """Open a stage's panel, pressing again when a press does not take.

        Args:
            label: The stage's label Box.
            pause: Seconds to let the panel draw once it is up.

        Returns:
            True once the panel is up.
        """
        return self.press_until(lambda: self.click(label) or True, STAGE_PANEL, box=self.box.right, pause=pause, what=label.name)

    def play_unplayed(self, stage, seen):
        """Open one stage and play it, refusing one that looks to have been played already.

        Args:
            stage: The stage's label Box.
            seen: Titles of the stages already played on this pass, added to here.

        Returns:
            A `Played`, `ALREADY_CLEARED` when the stage needs no playing, or None when it would not open, offers no way to play it, has come round again,
            or did not finish.
        """
        if not self.open_panel(stage):
            return None
        if not self.wait_ocr(match=STAGE_BUTTON, box=self.box.bottom_right, time_out=5):
            self.log_info(f'{stage.name} offers neither View nor Challenge')
            return None
        boxes = self.ocr()
        title = self.read_title(boxes)
        auto = self.find_boxes(boxes, match=AUTO, boundary=self.box.bottom_right)
        # A live Auto marks a cleared stage, which is refused before the press.
        if auto and self.auto_is_live(auto[0]):
            self.log_info(f'{title or stage.name} offers a live Auto, so it is cleared already, not playing it')
            return ALREADY_CLEARED
        if title in seen:
            # An unreadable title is remembered too, so a second one stops the part rather than replaying a stage for ever.
            self.log_info(f'{title or "an unnamed stage"} may have been played with no check mark, not playing it again')
            return None
        seen.add(title)
        return self.play_stage()
