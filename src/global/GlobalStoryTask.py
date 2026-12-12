"""Clear the Story of each running event, then first-clear its Supply stages.

The task walks each open part's stage map, plays every stage that is unlocked and has no check mark, and stops at what it does not understand. Stage
labels are judged by their pixels, since two stages can read as the same text. It runs from its own row on the Global Checks tab.
"""

import re
import time
from typing import NamedTuple

import numpy as np
from ok import Box
from ok import find_boxes_by_name

from src.core.BaseGfTask import map_re

from .BaseGlobalTask import CONFIRM
from .BaseGlobalTask import DO_NOT_REMIND
from .BaseGlobalTask import PAGE_DRAW_PAUSE
from .BaseGlobalTask import POP_UPS
from .BaseGlobalTask import PRESS_ATTEMPTS
from .BaseGlobalTask import first_counter
from .GlobalDailyTask import EVENT_BATTLE_TIME_OUT
from .GlobalDailyTask import MAP_TITLE_BAND
from .GlobalDailyTask import STAGE_PANEL
from .GlobalDailyTask import STAGE_PIECE
from .GlobalDailyTask import STAGE_STEP
from .VerifyTasks import _SingleDailyFlow

# The strip a part's stage nodes are drawn in. It starts under the part's name and stops above the tab strip, and takes in the side stages that sit
# above and below the main line.
TREE_BAND = (0.0, 0.27, 1.0, 0.70)
# Where the game puts the latest uncleared main-line stage, as its label's centre: under the double chevron, on both Iliad parts and both maps. A side
# stage lands at (0.377, 0.331), outside the tolerance on purpose.
STAGE_SPOT = (0.359, 0.488)
SPOT_TOLERANCE = 0.05
# A label this close to the left edge is cut off by it, and pressing what is left of it lands on the back button's column.
EDGE_MARGIN = 0.03
# Two reads this close in height, and within `STAGE_STEP` across, are one label. The rows of a map are 0.15 apart.
STAGE_ROW = 0.05
# The check mark of a cleared stage, from the label's left edge and vertical centre.
CHECK_REGION = (0.047, -0.043, 0.063, -0.013)
# The check is the game's orange. It covered 0.23 of the region on every cleared stage and 0.000 on every uncleared or locked one.
CHECK_COLOUR = {'r': (200, 255), 'g': (70, 150), 'b': (0, 70)}
CHECK_MIN = 0.1
# A locked stage's label is dimmed. The 95th percentile of its brightness read 87 to 89, against 228 on an unlocked one.
LOCKED_BELOW = 160
# The skip button of a dialogue, top right. A story dialogue also has `Skip All`, which the end anchor keeps out. A battle writes it `SKIP>>`.
SKIP_ONE = re.compile(r'Skip(?!\s*All)[\s>»]*$', re.I)
SKIP_CORNER = (0.6, 0.0, 1.0, 0.08)
# Deploy screen, then the two screens that close a battle.
COMBAT_START = re.compile(r'Combat\s*Start', re.I)
COMPLETED = re.compile(r'^(?:Mission\s*)?Completed$', re.I)
OBJECTIVES = re.compile(r'Mission\s*Objectives', re.I)
CONFIRM_BUTTON = re.compile(r'^Confirm$', re.I)
# What a stage panel's button reads. A locked stage's panel has neither, so it is never pressed.
STAGE_BUTTON = re.compile(r'^(?:View|Challenge)$', re.I)
BOTTOM_RIGHT = (0.75, 0.85, 1.0, 1.0)
# The stage map's own title, which is all the two maps share.
MAP_TITLE = re.compile(r'^(?:Story|Supply)$', re.I)
# Where a click closes the first Mission Completed screen, clear of its squad list.
COMPLETED_CLICK = (0.5, 0.93)
# The stage's name in the panel header, under its recommended level. It tells stages apart where their map labels read alike.
STAGE_TITLE_BAND = (0.74, 0.095, 1.0, 0.16)
# How many looks in a row may show the bare map, with nothing played yet, before the panel is taken to have closed on a lost press.
MAP_LOST_LOOKS = 10
# How many stages a walk pulls across before giving up on finding the end, and how many stages one pass plays at most. A part has about 25.
TREE_STEPS = 30
STAGE_LIMIT = 60
# The counter bottom left of a map: stars on the Story map, which is what says how a battle went.
STAR_BAND = (0.05, 0.88, 0.2, 0.94)
STARS_PER_STAGE = 3
# The single-flow task's count rows.
STAGES_PLAYED = 'Stages played'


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


def stage_action(boxes, width, height):
    """Decide what to do with the screen showing while a stage is being played.

    No order of dialogue and battle is assumed, so each look is judged on its own.

    Args:
        boxes: One OCR read of the whole frame.
        width: Frame width in pixels.
        height: Frame height in pixels.

    Returns:
        An (action, Box) pair. The action is `skip`, `remind`, `combat`, `confirm`, `completed`, `popup`, `press`, `map` or `wait`, and the Box is
        what to click for it, or None where there is nothing to.
    """
    everywhere = (0.0, 0.0, 1.0, 1.0)
    if found := within(boxes, width, height, SKIP_CORNER, SKIP_ONE):
        return 'skip', found
    if (found := within(boxes, width, height, everywhere, DO_NOT_REMIND)) and within(boxes, width, height, everywhere, CONFIRM):
        return 'remind', found
    if found := within(boxes, width, height, everywhere, COMBAT_START):
        return 'combat', found
    panel = within(boxes, width, height, everywhere, STAGE_PANEL)
    confirm = within(boxes, width, height, BOTTOM_RIGHT, CONFIRM_BUTTON)
    if confirm and not panel and within(boxes, width, height, everywhere, OBJECTIVES):
        return 'confirm', confirm
    if found := within(boxes, width, height, everywhere, COMPLETED):
        return 'completed', found
    if found := within(boxes, width, height, everywhere, POP_UPS):
        return 'popup', found
    if panel:
        button = within(boxes, width, height, BOTTOM_RIGHT, STAGE_BUTTON)
        return ('press', button) if button else ('wait', None)
    if found := within(boxes, width, height, MAP_TITLE_BAND, MAP_TITLE):
        return 'map', found
    return 'wait', None


class GlobalStoryTask(_SingleDailyFlow):
    """Plays the uncleared Story and Supply stages of the running events."""

    flow = 'clear_event_story'

    def __init__(self, *args, **kwargs):
        """Build the task and the notes a run keeps.

        Args:
            *args: Passed to the framework task.
            **kwargs: Passed to the framework task.
        """
        super().__init__(*args, **kwargs)
        # The direction and stage title of the last walking step, so a map that no longer moves is told apart from one that does.
        self.walked = None
        # Stages played this run, and the battles that came away with fewer than `STARS_PER_STAGE`.
        self.stages_played = 0
        self.short_stages = []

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
        band = self.box_of_screen(*TREE_BAND)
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
            True when the orange check is beside it.
        """
        left, top, right, bottom = CHECK_REGION
        middle = label.y + label.height / 2
        x, y = int(label.x + self.width * left), int(middle + self.height * top)
        check = Box(x, y, int(self.width * (right - left)), int(self.height * (bottom - top)))
        return self.calculate_color_percentage(CHECK_COLOUR, check) >= CHECK_MIN

    def is_locked(self, label):
        """Whether a stage cannot be opened yet.

        Args:
            label: The stage's label Box, from `stage_labels`.

        Returns:
            True when its text is dimmed.
        """
        patch = label.crop_frame(self.frame)
        return bool(np.percentile(patch.max(axis=2), 95) < LOCKED_BELOW)

    def stage_on_spot(self):
        """Find the stage the map has put under its chevron.

        Returns:
            The label Box, or None when no label is there.
        """
        x, y = STAGE_SPOT
        for label in self.stage_labels():
            centre_x, centre_y = (label.x + label.width / 2) / self.width, (label.y + label.height / 2) / self.height
            if abs(centre_x - x) <= SPOT_TOLERANCE and abs(centre_y - y) <= SPOT_TOLERANCE:
                return label
        return None

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Playing a stage

    def play_stage(self):
        """Play the stage whose panel is open, until its map is back.

        An unknown screen is waited on and never clicked, so a defeat or anything new runs out the time and is left for `stop_flow` to save.

        Returns:
            A `Played`, or None when the stage did not get back to its map.
        """
        title, fought, played = '', False, False
        presses, maps = 0, 0
        deadline = time.time() + EVENT_BATTLE_TIME_OUT
        while time.time() < deadline:
            self.next_frame()
            boxes = self.ocr()
            action, box = stage_action(boxes, self.width, self.height)
            maps = maps + 1 if action == 'map' else 0
            if action == 'press' and played:
                # A panel once the stage has run is the next one's. Pressing it would play a stage nobody checked.
                self.back()
                return Played(fought, title)
            if action == 'press' and presses < PRESS_ATTEMPTS:
                title = title or self.read_title(boxes)
                presses += 1
                self.click(box, after_sleep=3)
            elif action in ('skip', 'combat', 'confirm', 'popup'):
                played = True
                fought = fought or action == 'combat'
                self.click(box, after_sleep=3 if action in ('combat', 'confirm') else 2)
            elif action == 'completed':
                played = True
                self.click_relative(*COMPLETED_CLICK, after_sleep=2)
            elif action == 'remind':
                self.click(box, after_sleep=0.2)
                self.click(self.find_boxes(boxes, match=CONFIRM), after_sleep=2)
            elif maps >= 2 and played:
                return Played(fought, title)
            elif maps >= MAP_LOST_LOOKS:
                self.log_info('the stage panel closed without the stage running')
                return None
            else:
                self.sleep(2)
        self.log_info(f'the stage did not get back to its map within {EVENT_BATTLE_TIME_OUT}s')
        return None

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Finding the stages to play

    def read_title(self, boxes):
        """Read a stage's name off its open panel.

        Args:
            boxes: One OCR read of the whole frame.

        Returns:
            The name, or an empty string when none was read.
        """
        return ' '.join(box.name for box in self.find_boxes(boxes, boundary=self.box_of_screen(*STAGE_TITLE_BAND)))

    def open_panel(self, label):
        """Open a stage's panel, pressing again when a press does not take.

        Args:
            label: The stage's label Box.

        Returns:
            True once the panel is up.
        """
        return self.press_until(lambda: self.click(label) or True, STAGE_PANEL, box=self.box.right, what=label.name)

    def walk_tree(self, direction, labels=None):
        """Move the map along by opening the outermost stage that way and closing it again, since a swipe does nothing on it.

        The end is reached when no stage lies past the spot, or when the stage pulled across is the one pulled across last time.

        Args:
            direction: -1 to walk left, 1 to walk right.
            labels: The stage labels on screen when already read, from `stage_labels`. None reads them here.

        Returns:
            True when the map was moved along, False at that end, and None when the map could not be read or the stage did not open.
        """
        if labels is None:
            labels = self.stage_labels()
        if not labels:
            self.log_info('read no stage labels on the map')
            return None
        spot = STAGE_SPOT[0] * self.width
        beyond = [label for label in labels if (label.x + label.width / 2 - spot) * direction > self.width * STAGE_STEP]
        if not beyond:
            return False
        if not self.open_panel(beyond[-1] if direction > 0 else beyond[0]):
            return None
        title = self.read_title(self.ocr())
        self.back()
        self.sleep(1)
        if title and self.walked == (direction, title):
            return False
        self.walked = (direction, title)
        return True

    def walk_to_start(self):
        """Walk the map to its left end.

        Returns:
            True once there, False when the walk got stuck.
        """
        self.walked = None
        for _ in range(TREE_STEPS):
            moved = self.walk_tree(-1)
            if not moved:
                return moved is False
        return False

    def open_stage_in_view(self, labels=None):
        """Find a stage on screen that can be played and has not been.

        A label whose check mark would fall off the right edge is left for the next step of the walk, where all of it shows.

        Args:
            labels: The stage labels on screen when already read, from `stage_labels`. None reads them here.

        Returns:
            The leftmost such label Box, or None.
        """
        limit = self.width * (1 - CHECK_REGION[2])
        if labels is None:
            labels = self.stage_labels()
        return next((label for label in labels if label.x < limit and not self.is_cleared(label) and not self.is_locked(label)), None)

    def play(self, stage, seen):
        """Open one stage and play it, noting a battle that came away short of its stars.

        Args:
            stage: The stage's label Box.
            seen: Titles of the stages already played on this pass, added to here.

        Returns:
            True once it has been played. False when it would not open, offers no way to play it, has come round again, or did not finish.
        """
        if not self.open_panel(stage):
            return False
        if not self.wait_ocr(match=STAGE_BUTTON, box=self.box.bottom_right, time_out=5):
            self.log_info(f'{stage.name} offers neither View nor Challenge')
            return False
        title = self.read_title(self.ocr())
        if title and title in seen:
            # Refused before the press, which on a Supply stage would spend another ticket.
            self.log_info(f'{title} was played and has no check mark, not playing it again')
            return False
        seen.add(title)
        before = self.stars()
        played = self.play_stage()
        if not played:
            return False
        self.stages_played += 1
        self.tally(STAGES_PLAYED, self.stages_played)
        if played.fought and before is not None and (after := self.stars()) is not None and after - before < STARS_PER_STAGE:
            self.log_info(f'{title or stage.name} finished with {after - before} of {STARS_PER_STAGE} stars')
            self.short_stages.append(title or stage.name)
        return True

    def stars(self):
        """Read the counter bottom left of the map.

        Returns:
            How many are collected, or None when it could not be read.
        """
        for box in self.ocr(box=self.box_of_screen(*STAR_BAND)):
            if counter := first_counter(box.name):
                return counter[0]
        return None

    def clear_from_spot(self, uses_tickets):
        """Play the stage under the chevron for as long as a new one keeps landing there.

        Args:
            uses_tickets: True on the Supply map, where every first clear costs an event ticket.

        Returns:
            True when there is nothing left to play there, False when the part has to stop.
        """
        seen = set()
        for _ in range(STAGE_LIMIT):
            self.sleep(PAGE_DRAW_PAUSE)
            stage = self.stage_on_spot()
            if not stage or self.is_cleared(stage) or self.is_locked(stage):
                return True
            if uses_tickets and self.no_event_tickets():
                self.log_info('No event tickets left for the rest of the Supply stages.', notify=True)
                return True
            if not self.play(stage, seen):
                return False
        return False

    def clear_side_stages(self):
        """Walk the whole map and play every open stage off the main line, until none is left.

        Returns:
            True when none is left, False when the part has to stop.
        """
        seen = set()
        for _ in range(STAGE_LIMIT):
            if not self.walk_to_start():
                return False
            self.walked = None
            for _ in range(TREE_STEPS):
                labels = self.stage_labels()
                if stage := self.open_stage_in_view(labels):
                    break
                if not (moved := self.walk_tree(1, labels)):
                    return moved is False
            else:
                return False
            if not self.play(stage, seen):
                return False
        return False
