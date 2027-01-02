"""Clear the Story of each running event. Its Supply stages are left to Run Event Supply.

The task walks each open part's stage map, plays every stage that is unlocked and has no check mark, and stops at what it does not understand. Stage
labels are judged by their pixels, since two stages can read as the same text. It runs from its own row on the Global Checks tab.
"""

import re
from typing import NamedTuple

from ok import Box

from src.region import GLOBAL_CHECKS_GROUP
from src.region import GLOBAL_CHECKS_ICON
from src.task_icons import ORANGE
from src.task_icons import two_tone

from .BaseGlobalTask import PAGE_DRAW_PAUSE
from .BaseGlobalTask import first_counter
from .GlobalDailyTask import BANNER_SLOTS
from .GlobalDailyTask import open_part_links
from .GlobalDailyTask import part_titles
from .StageMap import ALREADY_CLEARED
from .StageMap import MAP_TITLE_BAND
from .StageMap import STAGE_LIMIT
from .StageMap import STAGE_PANEL
from .StageMap import STAGE_STEP
from .VerifyTasks import _SingleDailyFlow

# Where the game puts the latest uncleared main-line stage, as its label's centre: under the double chevron, on both Iliad parts and both maps. A side
# stage lands at (0.377, 0.331), outside the tolerance on purpose.
STAGE_SPOT = (0.359, 0.488)
SPOT_TOLERANCE = 0.05
# How far apart the stages of a row sit, 460 pixels at 1920 wide. A story label often goes unread behind its waveform, so the walk presses this far
# from the spot before taking it that no stage is there.
STAGE_PITCH = 0.24
# How long that press gets to raise a panel. Nothing comes up where there is no stage.
PITCH_PANEL_WAIT = 3
# How long a panel the walk only reads a name off gets to draw, shorter than for one about to be pressed.
WALK_PANEL_PAUSE = 0.5
# An emulator's map does take a swipe. This drag, over the empty strip under the stages, moves it about two stages and leaves half the view shared.
SWIPE_FROM = 0.68
SWIPE_TO = 0.36
SWIPE_HEIGHT = 0.78
# How far a label can read from its last position and still not have moved, as a fraction of frame width.
SWIPE_STILL = 0.03
# The map glides on after a drag. It is read after this pause, then again until two reads agree, at most `SWIPE_LOOKS` more times.
SWIPE_SETTLE = 1
SWIPE_LOOKS = 5
# How many stages a walk pulls across before giving up on finding the end. Part 1 has 24 along its main line alone.
TREE_STEPS = 45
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
    titled = {number for _, number in part_titles(boxes)}
    return parts, sorted(titled - links.keys())


class GlobalStoryTask(_SingleDailyFlow):
    """Plays the uncleared Story stages of the running events."""

    flow = 'clear_event_story'
    counts = (STAGES_PLAYED, STARS)
    keeps = (BANNER_SLOTS,)

    def __init__(self, *args, **kwargs):
        """Build the task and the notes a run keeps.

        Args:
            *args: Passed to the framework task.
            **kwargs: Passed to the framework task.
        """
        super().__init__(*args, **kwargs)
        self.name = 'Clear Event Story'
        self.description = 'Plays every uncleared Story stage of each running event.'
        self.group_name = GLOBAL_CHECKS_GROUP
        self.group_icon = GLOBAL_CHECKS_ICON
        self.icon = two_tone('event-story', ORANGE)
        # The stage title the last walking step pulled across, so a map that no longer moves is told apart from one that does.
        self.walked = None
        # Stages played this run, and the battles that came away with fewer than `STARS_PER_STAGE`.
        self.stages_played = 0
        self.short_stages = []

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Reading the stage map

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
    # Finding the stages to play

    def walk_tree(self, direction, labels=None):
        """Move the map along. An emulator swipes. On PC a swipe does nothing, so the outermost stage that way is opened and closed again.

        On PC with no label read past the spot, the place where the next stage would sit is pressed. The end is reached when that raises no panel, or when
        the stage pulled across is the one pulled across last time.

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
        if self.is_adb():
            return self.swipe_tree(direction, labels)
        spot = STAGE_SPOT[0] * self.width
        beyond = [label for label in labels if (label.x + label.width / 2 - spot) * direction > self.width * STAGE_STEP]
        if beyond:
            if not self.open_panel(beyond[-1] if direction > 0 else beyond[0], pause=WALK_PANEL_PAUSE):
                return None
        else:
            self.click_relative(STAGE_SPOT[0] + direction * STAGE_PITCH, STAGE_SPOT[1])
            if not self.wait_ocr(match=STAGE_PANEL, box=self.box.right, time_out=PITCH_PANEL_WAIT):
                return False
        title = self.read_title()
        self.back()
        self.sleep(1)
        if title and title == self.walked:
            return False
        self.walked = title
        return True

    def swipe_tree(self, direction, labels):
        """Drag an emulator's map along.

        Args:
            direction: -1 to walk left, 1 to walk right.
            labels: The stage label Boxes on screen before the drag.

        Returns:
            True when the map was moved along, False when most labels stayed where they were, which is that end.
        """
        start, end = (SWIPE_FROM, SWIPE_TO) if direction > 0 else (SWIPE_TO, SWIPE_FROM)
        self.swipe_relative(start, SWIPE_HEIGHT, end, SWIPE_HEIGHT, duration=1)
        # `swipe_relative` has a settle time of its own, which an emulator does not wait out.
        self.sleep(SWIPE_SETTLE)
        self.next_frame()
        after = self.stage_labels()
        for _ in range(SWIPE_LOOKS):
            self.next_frame()
            previous, after = after, self.stage_labels()
            if self.unmoved(previous, after):
                break
        return not self.unmoved(labels, after)

    def unmoved(self, before, after):
        """Tell whether the map sits where it did between two reads of its labels.

        Args:
            before: The stage label Boxes from the earlier read.
            after: The stage label Boxes from the later read.

        Returns:
            True when most labels in `after` are where `before` had them.
        """
        # By name and place together, since a drag of two stages puts another label about where each one was.
        still = [label for label in after
                 if any(old.name == label.name and abs(old.x - label.x) <= self.width * SWIPE_STILL for old in before)]
        return len(still) * 2 > len(after)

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

    def play(self, stage, seen):
        """Open one stage and play it, noting a battle that came away short of its stars.

        Args:
            stage: The stage's label Box.
            seen: Titles of the stages already played on this pass, added to by `play_unplayed`.

        Returns:
            True once it has been played. False when `play_unplayed` could not.
        """
        before = self.stars()
        played = self.play_unplayed(stage, seen)
        if not played or played is ALREADY_CLEARED:
            return False
        self.stages_played += 1
        self.tally(STAGES_PLAYED, self.stages_played)
        if played.fought and before is not None and (after := self.stars()) is not None and after[0] - before[0] < STARS_PER_STAGE:
            self.log_info(f'{played.title or stage.name} finished with {after[0] - before[0]} of {STARS_PER_STAGE} stars')
            self.short_stages.append(played.title or stage.name)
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

    def clear_side_stages(self):
        """Walk the map and play every open stage off the main line, until none is left.

        The walk carries on from wherever a stage leaves the map. It goes back to the left end only on reaching the right one, and is done once a whole
        pass from there finds nothing.

        Returns:
            True when none is left, False when the part has to stop.
        """
        seen = set()
        for _ in range(STAGE_LIMIT):
            self.walked, from_start = None, False
            # Room for the rest of this pass and then a whole one from the left end.
            for _ in range(TREE_STEPS * 2):
                labels = self.stage_labels()
                if stage := self.open_stage_in_view(labels):
                    break
                if moved := self.walk_tree(1, labels):
                    continue
                if moved is None:
                    return False
                if from_start:
                    return True
                if not self.walk_to_start():
                    return False
                self.walked, from_start = None, True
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
        if (slots := self.configured_slots('the event story')) is None:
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
            return None
        if not (boxes := self.read_part_band()):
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
        # The cards on the event page that is up, or None once it has been left.
        page = parts
        for part in parts:
            if part.story == 100:
                self.log_info(f'Part {part.number:g} is already at 100%.')
                continue
            if page is None:
                # Read again, since the link has to be pressed on the page as it now is.
                if not (cards := self.read_parts(slot)):
                    return True
                page = cards[0]
            fresh = next((card for card in page if card.number == part.number), None)
            page = None
            if not fresh:
                self.stop_flow(f'Could not find the Part {part.number:g} card again, skipping it.', dump='event_story')
            elif not self.clear_part(slot, fresh, stars):
                self.stop_flow(f'Part {part.number:g} stopped early.', dump='event_story')
            else:
                self.go_home()
        if page is not None:
            self.go_home()
        return True

    def clear_part(self, slot, part, stars):
        """Play one part's Story stages.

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
            if self.read_part_band():
                self.click(part.link)
            return True

        if not self.press_until(press_card, STORY_TITLE, box=self.box_of_screen(*MAP_TITLE_BAND), time_out=MAP_LOAD_TIME_OUT,
                                what=f'Part {part.number:g}'):
            return False
        if not (self.clear_from_spot() and self.clear_side_stages()):
            return False
        if counter := self.stars():
            stars[(slot, part.number)] = text = f'{counter[0]}/{counter[1]}'
            self.tally(STARS, text)
        return True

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
