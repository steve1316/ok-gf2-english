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
from src.region import GLOBAL_CHECKS_GROUP
from src.region import GLOBAL_CHECKS_ICON
from src.task_icons import ORANGE
from src.task_icons import two_tone

from .BaseGlobalTask import CONFIRM
from .BaseGlobalTask import DO_NOT_REMIND
from .BaseGlobalTask import PAGE_DRAW_PAUSE
from .BaseGlobalTask import POP_UPS
from .BaseGlobalTask import PRESS_ATTEMPTS
from .BaseGlobalTask import first_counter
from .GlobalDailyTask import AUTO
from .GlobalDailyTask import AUTO_LIVE_COLOUR
from .GlobalDailyTask import AUTO_LIVE_MIN
from .GlobalDailyTask import BANNER_SLOTS
from .GlobalDailyTask import BANNER_SLOTS_DEFAULT
from .GlobalDailyTask import BANNER_SLOTS_TEXT
from .GlobalDailyTask import EVENT_BATTLE_TIME_OUT
from .GlobalDailyTask import EVENT_SLOTS
from .GlobalDailyTask import MAP_TITLE_BAND
from .GlobalDailyTask import PART_BAND
from .GlobalDailyTask import PART_NUMBER
from .GlobalDailyTask import STAGE_PANEL
from .GlobalDailyTask import STAGE_PIECE
from .GlobalDailyTask import STAGE_STEP
from .GlobalDailyTask import open_part_links
from .GlobalDailyTask import parse_banner_slots
from .VerifyTasks import _SingleDailyFlow

# The strip a part's stage nodes are drawn in. It starts under the part's name and stops above the tab strip, and takes in the side stages that sit
# above and below the main line.
TREE_BAND = (0.0, 0.27, 1.0, 0.70)
# Where the game puts the latest uncleared main-line stage, as its label's centre: under the double chevron, on both Iliad parts and both maps. A side
# stage lands at (0.377, 0.331), outside the tolerance on purpose.
STAGE_SPOT = (0.359, 0.488)
SPOT_TOLERANCE = 0.05
# How far apart the stages of a row sit, 460 pixels at 1920 wide. A story label often goes unread behind its waveform, so the walk presses this far
# from the spot before taking it that no stage is there.
STAGE_PITCH = 0.24
# How long that press gets to raise a panel. Nothing comes up where there is no stage.
PITCH_PANEL_WAIT = 3
# A label this close to the left edge is cut off by it, and pressing what is left of it lands on the back button's column.
EDGE_MARGIN = 0.03
# Two reads this close in height, and within `STAGE_STEP` across, are one label. The rows of a map are 0.15 apart.
STAGE_ROW = 0.05
# The check mark of a cleared stage, from the label's left edge and vertical centre.
CHECK_REGION = (0.047, -0.043, 0.063, -0.013)
# The same mark from the label's right edge, which holds for a longer code such as `KA-1-10`. It sat 4 to 7 pixels right of every whole label,
# while the region above still serves a label that OCR cut short.
CHECK_AFTER = (-0.005, 0.011)
# The check is the game's orange. It covered 0.23 of the region on every cleared stage and 0.000 on every uncleared or locked one.
CHECK_COLOUR = {'r': (200, 255), 'g': (70, 150), 'b': (0, 70)}
CHECK_MIN = 0.1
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
CONFIRM_BUTTON = re.compile(r'^Confirm$', re.I)
# What a stage panel's button reads. A locked stage's panel has neither, so it is never pressed.
STAGE_BUTTON = re.compile(r'^(?:View|Challenge)$', re.I)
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
AUTO_ON_COLOUR = {'r': (90, 255), 'g': (60, 200), 'b': (0, 70)}
AUTO_ON_MIN = 0.1
# A tutorial popup, such as `Special Perspective` in a first battle, closes only from the X at top right, which OCR cannot read. The X is its
# centre, at this height and width, with arms `CROSS_ARM` of the frame height long. On the popup the X's darkest point read 200 and the brightest
# point beside it 51. Across the other kept story screens the first peaked at 119, and there the second read 164.
CLOSE_CROSS = (0.969, 0.0454)
CROSS_ARM = 0.01
CROSS_LIT = 150
CROSS_DARK = 100
# The stage's name in the panel header, under its recommended level. It tells stages apart where their map labels read alike.
STAGE_TITLE_BAND = (0.74, 0.095, 1.0, 0.16)
# How many looks in a row may show the bare map, with nothing played yet, before the panel is taken to have closed on a lost press.
MAP_LOST_LOOKS = 10
# How many stages a walk pulls across before giving up on finding the end, and how many stages one pass plays at most. Part 1 has 24 along its main line alone.
TREE_STEPS = 45
STAGE_LIMIT = 60
# The counter bottom left of a map: stars on the Story map, which is what says how a battle went.
STAR_BAND = (0.05, 0.88, 0.2, 0.94)
STARS_PER_STAGE = 3
# A part card's links, its Story one and its Supply one. OCR usually reads the two as one box, such as "Story 23% Supply 100%".
PART_LINK = re.compile(r'Story|Suppl', re.I)
STORY_PERCENT = re.compile(r'Story\s*(\d+)\s*%', re.I)
SUPPLY_PERCENT = re.compile(r'Suppl(?:y|ies)\s*(\d+)\s*%', re.I)
STORY_TITLE = re.compile(r'^Story$', re.I)
# How long a part's map gets to load off its card.
MAP_LOAD_TIME_OUT = 10
# The single-flow task's count rows.
STAGES_PLAYED = 'Stages played'
STARS = 'Stars'


class Part(NamedTuple):
    """One open part of an event, as its card shows it."""

    # The part number off the card's title, such as 1.5, or 0 when it could not be read.
    number: float
    # The card's link, which opens the part's map.
    link: Box
    # The card's Story percentage, or None when it could not be read.
    story: int | None
    # The card's Supply percentage, or None when it could not be read.
    supply: int | None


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
    everywhere = (0.0, 0.0, 1.0, 1.0)
    if found := within(boxes, width, height, SKIP_CORNER, SKIP_ONE):
        return 'skip', skip_button(found)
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
    if found := within(boxes, width, height, TURN_BAND, BATTLE_TURN):
        return 'battle', found
    if panel:
        button = within(boxes, width, height, BOTTOM_RIGHT, STAGE_BUTTON)
        return ('press', button) if button else ('wait', None)
    if found := within(boxes, width, height, MAP_TITLE_BAND, MAP_TITLE):
        return 'map', found
    return 'wait', None


def read_cards(boxes, width):
    """Read the open parts off an event page's cards.

    Args:
        boxes: What OCR read across the part cards.
        width: Frame width in pixels.

    Returns:
        A `(parts, locked)` pair: the open `Part`s oldest first, and the numbers of the parts that are not open yet.
    """
    links = {}
    for number, link in open_part_links(boxes, width, PART_LINK):
        links.setdefault(number, []).append(link)

    def percent(found, pattern):
        """The percentage `pattern` reads in any of one card's links, or None."""
        return next((int(match.group(1)) for link in found if (match := pattern.search(link.name))), None)

    parts = [Part(number, found[0], percent(found, STORY_PERCENT), percent(found, SUPPLY_PERCENT)) for number, found in sorted(links.items())]
    titled = {float(match.group(1)) for box in boxes if box.name and (match := PART_NUMBER.search(box.name))}
    return parts, sorted(titled - links.keys())


class GlobalStoryTask(_SingleDailyFlow):
    """Plays the uncleared Story and Supply stages of the running events."""

    flow = 'clear_event_story'
    counts = (STAGES_PLAYED, STARS)

    def __init__(self, *args, **kwargs):
        """Build the task and the notes a run keeps.

        Args:
            *args: Passed to the framework task.
            **kwargs: Passed to the framework task.
        """
        super().__init__(*args, **kwargs)
        self.name = 'Clear Event Story'
        self.description = 'Plays every uncleared Story stage of each running event, then first-clears its Supply stages. Spends event tickets.'
        self.group_name = GLOBAL_CHECKS_GROUP
        self.group_icon = GLOBAL_CHECKS_ICON
        self.icon = two_tone('event-story', ORANGE)
        # Taken off with the other flows' settings, and put back alone, so this shows and saves Global Daily's value.
        self.default_config[BANNER_SLOTS] = BANNER_SLOTS_DEFAULT
        self.config_description[BANNER_SLOTS] = BANNER_SLOTS_TEXT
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
        y = int(label.y + label.height / 2 + self.height * top)
        spots = [(label.x + self.width * left, right - left), (label.x + label.width + self.width * CHECK_AFTER[0], CHECK_AFTER[1] - CHECK_AFTER[0])]
        return any(self.calculate_color_percentage(CHECK_COLOUR, Box(int(x), y, int(self.width * wide), int(self.height * (bottom - top)))) >= CHECK_MIN
                   for x, wide in spots)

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

        A fight has its auto toggle turned on when it is off. A line spoken mid-mission has no `Skip`, so once the stage has been pressed a screen with nothing recognised is tapped at `TAP_SPOT`.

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
                lit = self.calculate_color_percentage(AUTO_ON_COLOUR, self.box_of_screen(*AUTO_TOGGLE)) >= AUTO_ON_MIN
                unlit = 0 if lit else unlit + 1
                if unlit >= 2:
                    self.log_info('auto is off in this battle, turning it on')
                    self.click_relative((AUTO_TOGGLE[0] + AUTO_TOGGLE[2]) / 2, (AUTO_TOGGLE[1] + AUTO_TOGGLE[3]) / 2, after_sleep=2)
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

    def walk_tree(self, direction):
        """Move the map along by opening the outermost stage that way and closing it again, since a swipe does nothing on it.

        With no label read past the spot, the place where the next stage would sit is pressed. The end is reached when that raises no panel, or when
        the stage pulled across is the one pulled across last time.

        Args:
            direction: -1 to walk left, 1 to walk right.

        Returns:
            True when the map was moved along, False at that end, and None when the map could not be read or the stage did not open.
        """
        labels = self.stage_labels()
        if not labels:
            self.log_info('read no stage labels on the map')
            return None
        spot = STAGE_SPOT[0] * self.width
        beyond = [label for label in labels if (label.x + label.width / 2 - spot) * direction > self.width * STAGE_STEP]
        if beyond:
            if not self.open_panel(beyond[-1] if direction > 0 else beyond[0]):
                return None
        else:
            self.click_relative(STAGE_SPOT[0] + direction * STAGE_PITCH, STAGE_SPOT[1])
            if not self.wait_ocr(match=STAGE_PANEL, box=self.box.right, time_out=PITCH_PANEL_WAIT):
                return False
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

    def open_stage_in_view(self):
        """Find a stage on screen that can be played and has not been.

        A label whose check mark would fall off the right edge is left for the next step of the walk, where all of it shows.

        Returns:
            The leftmost such label Box, or None.
        """
        limit = self.width * (1 - CHECK_REGION[2])
        return next((label for label in self.stage_labels() if label.x < limit and not self.is_cleared(label) and not self.is_locked(label)), None)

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
        boxes = self.ocr()
        title = self.read_title(boxes)
        auto = self.find_boxes(boxes, match=AUTO, boundary=self.box.bottom_right)
        # Both refused before the press, which on a Supply stage would spend a ticket.
        if auto and self.calculate_color_percentage(AUTO_LIVE_COLOUR, auto[0]) >= AUTO_LIVE_MIN:
            self.log_info(f'{title or stage.name} offers a live Auto, so it is cleared already, not playing it')
            return False
        if title in seen:
            # An unreadable title is remembered too, so a second one stops the part rather than replaying a stage for ever.
            self.log_info(f'{title or "an unnamed stage"} may have been played with no check mark, not playing it again')
            return False
        seen.add(title)
        before = self.stars()
        played = self.play_stage()
        if not played:
            return False
        self.stages_played += 1
        self.tally(STAGES_PLAYED, self.stages_played)
        if played.fought and before is not None and (after := self.stars()) is not None and after[0] - before[0] < STARS_PER_STAGE:
            self.log_info(f'{title or stage.name} finished with {after[0] - before[0]} of {STARS_PER_STAGE} stars')
            self.short_stages.append(title or stage.name)
        return True

    def stars(self):
        """Read the counter bottom left of the map.

        Returns:
            A `(collected, total)` pair, or None when it could not be read.
        """
        for box in self.ocr(box=self.box_of_screen(*STAR_BAND)):
            if counter := first_counter(box.name):
                return counter
        return None

    def clear_from_spot(self):
        """Play the stage under the chevron for as long as a new one keeps landing there.

        Returns:
            True when there is nothing left to play there, False when the part has to stop.
        """
        seen = set()
        for _ in range(STAGE_LIMIT):
            self.sleep(PAGE_DRAW_PAUSE)
            stage = self.stage_on_spot()
            if not stage or self.is_cleared(stage) or self.is_locked(stage):
                return True
            if not self.play(stage, seen):
                return False
        return False

    def clear_supply(self, tickets):
        """First-clear the Supply stages, one event ticket each.

        The stage is not taken from under the chevron, since the Supply map stops scrolling before its last stages get there.

        Args:
            tickets: How many event tickets are left.

        Returns:
            True when nothing is left that can be played, False when the part has to stop.
        """
        seen = set()
        for _ in range(STAGE_LIMIT):
            self.sleep(PAGE_DRAW_PAUSE)
            if not (stage := self.open_stage_in_view()):
                # Looked at twice, since one read can lose a label.
                self.sleep(PAGE_DRAW_PAUSE)
                if not (stage := self.open_stage_in_view()):
                    return True
            if tickets <= 0:
                self.log_info('No event tickets left for the rest of the Supply stages.', notify=True)
                return True
            if not self.play(stage, seen):
                return False
            tickets -= 1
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
                if stage := self.open_stage_in_view():
                    break
                if not (moved := self.walk_tree(1)):
                    return moved is False
            else:
                return False
            if not self.play(stage, seen):
                return False
        return False

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Running the events

    def clear_event_story(self):
        """Clear every open part of the event in each configured banner slot, then say how far each got."""
        try:
            slots = parse_banner_slots(self.config.get(BANNER_SLOTS))
        except ValueError:
            self.log_info(f'The {BANNER_SLOTS} setting is not a list of banner positions from 1 to {EVENT_SLOTS}, skipping the event story.', notify=True)
            return
        self.stages_played, self.short_stages = 0, []
        stars = {}
        self.report([slot for slot in slots if self.clear_event(slot, stars)], stars)

    def read_parts(self, slot):
        """Open an event from the home screen and read its part cards, leaving the event page up.

        Args:
            slot: Which banner to open, counting from 1 at the top.

        Returns:
            The `(parts, locked)` pair from `read_cards`, or None when the flow had to stop for this slot.
        """
        if not self.open_event(slot):
            return self.stop_flow(f'No event banner in slot {slot} on the home screen, skipping.', dump=f'no_event_banner_slot_{slot}') or None
        boxes = self.find_boxes(self.ocr(box=self.box.bottom), boundary=self.box_of_screen(*PART_BAND))
        if not any(box.name and PART_NUMBER.search(box.name) for box in boxes):
            return self.stop_flow(f'The event in slot {slot} has no part cards, skipping.') or None
        return read_cards(boxes, self.width)

    def clear_event(self, slot, stars):
        """Clear each open, unfinished part of one event.

        Args:
            slot: Which banner to open, counting from 1 at the top.
            stars: Star counters as `(slot, part number) -> "12/51"`, added to here.

        Returns:
            True when the slot held an event with part cards, which is what there is to report on.
        """
        if not (cards := self.read_parts(slot)):
            return False
        parts, locked = cards
        for number in locked:
            self.log_info(f'Part {number:g} is not open yet.')
        self.go_home()
        for part in parts:
            if part.story == 100 and part.supply == 100:
                self.log_info(f'Part {part.number:g} is already at 100%.')
                continue
            # Read again, since the link has to be pressed on the page as it now is.
            if not (cards := self.read_parts(slot)):
                return True
            fresh = next((card for card in cards[0] if card.number == part.number), None)
            if not fresh:
                self.stop_flow(f'Could not find the Part {part.number:g} card again, skipping it.', dump='event_story')
            elif not self.clear_part(slot, fresh, stars):
                self.stop_flow(f'Part {part.number:g} stopped early.', dump='event_story')
            else:
                self.go_home()
        return True

    def clear_part(self, slot, part, stars):
        """Play one part's Story stages, then first-clear its Supply stages.

        Args:
            slot: The banner slot the part belongs to.
            part: The `Part`, with the event page still up.
            stars: Star counters, added to here.

        Returns:
            True when nothing is left that can be played, False when something was not understood.
        """
        self.log_info(f'opening Part {part.number:g}')
        def press_card():
            # Only while the cards are still up, since a press repeated after a slow load would land on the map.
            if self.find_boxes(self.ocr(box=self.box.bottom), match=PART_NUMBER, boundary=self.box_of_screen(*PART_BAND)):
                self.click(part.link)
            return True

        if not self.press_until(press_card, STORY_TITLE, box=self.box_of_screen(*MAP_TITLE_BAND), time_out=MAP_LOAD_TIME_OUT,
                                what=f'Part {part.number:g}'):
            return False
        if part.story != 100:
            if not (self.clear_from_spot() and self.clear_side_stages()):
                return False
            if counter := self.stars():
                stars[(slot, part.number)] = f'{counter[0]}/{counter[1]}'
                self.tally(STARS, stars[(slot, part.number)])
        # Read on the Story map and counted down from there. On the Supply map the corner often cannot be read.
        if (tickets := self.event_tickets()) is None:
            self.log_info(f'Could not read the ticket count, so Part {part.number:g} Supply is left alone.', notify=True)
            return True
        return self.press_supply_tab() and self.clear_supply(tickets)

    def report(self, slots, stars):
        """Tell the user how far each part got, once.

        Args:
            slots: Banner slots that held an event with part cards.
            stars: Star counters read on the Story maps.
        """
        lines = []
        for slot in slots:
            if not (cards := self.read_parts(slot)):
                continue
            for part in cards[0]:
                story, supply = ('?' if value is None else f'{value}%' for value in (part.story, part.supply))
                counter = stars.get((slot, part.number))
                lines.append(f'Part {part.number:g} Story {story}, Supply {supply}' + (f', {counter} stars' if counter else ''))
            self.go_home()
        summary = f'Played {self.stages_played} stage(s). ' + '. '.join(lines)
        if self.short_stages:
            summary += f'. Under {STARS_PER_STAGE} stars: {", ".join(self.short_stages)}'
        self.log_info(summary, notify=True)
