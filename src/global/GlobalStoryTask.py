"""Clear the Story of each running event, then first-clear its Supply stages.

The task walks each open part's stage map, plays every stage that is unlocked and has no check mark, and stops at what it does not understand. Stage
labels are judged by their pixels, since two stages can read as the same text. It runs from its own row on the Global Checks tab.
"""

import numpy as np
from ok import Box
from ok import find_boxes_by_name

from src.core.BaseGfTask import map_re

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


class GlobalStoryTask(_SingleDailyFlow):
    """Plays the uncleared Story and Supply stages of the running events."""

    flow = 'clear_event_story'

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
