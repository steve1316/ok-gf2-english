import os
import re
import time
from collections import Counter

import cv2
import pywintypes
import win32api

from ok import Box, CaptureException, FinishedException, TaskDisabledException
from src.data.FeatureList import FeatureList as fL
from src.core.BaseGfTask import BaseGfTask
from src.info_table import DISABLED, DONE, ENDED_EARLY, FAILED

# What ends the whole run rather than the one flow that raised it: the task was stopped, the app is quitting,
# and the game window is gone. `run_flows` steps over anything else, but for these there is no next flow to
# move on to, so they go straight up to the executor, which is where the framework already sorts them out.
STOP_THE_RUN = (TaskDisabledException, FinishedException, CaptureException)

# The part of `STOP_THE_RUN` the user asked for. A lost game window ends the run as well, but its flow row reads Failed with the reason, not Stopped.
STOPPED_BY_USER = (TaskDisabledException, FinishedException)

# Shared on-screen vocabulary. Every pattern here is compiled with re.I, so no pattern needs its own
# character classes for case. Anything referenced by more than one module in this package belongs here
# rather than being restated, because the Global client does rename labels - Public Area became Crew Deck.
CONFIRM = re.compile(r'Confirm', re.I)
# The button alone, for a dialog whose own question starts with the word.
CONFIRM_BUTTON = re.compile(r'^Confirm$', re.I)
CANCEL = re.compile(r'Cancel', re.I)
CLICK_ANYWHERE = re.compile(r'(Click|Tap) anywhere', re.I)
CAMPAIGN = re.compile(r'Campaign', re.I)
CREW_DECK = re.compile(r'Public Area|Crew Deck', re.I)
SHOP = re.compile(r'\bShop\b', re.I)
COMMISSIONS = re.compile(r'Commissions', re.I)
# Commissions opens on Daily Quests. Regular Commissions is the tab beside it, and is the hub for
# Expansion Drills, Boss Fight, Peak Value Assessment and Boundary Push.
REGULAR_COMMISSIONS = re.compile(r'Regular Commissions', re.I)
SKIP = re.compile(r'Skip', re.I)
# A loading screen, by its label or its percentage. Tapping blind on one lands on whatever draws next, which upstream saw hang a battle settlement.
LOADING = re.compile(r'Loading|\d{1,3}\s*%', re.I)
# The button that opens a mode from its card in Regular Commissions. Every card carries one, so it is only
# ever safe to click through `click_card_button`, which picks the one belonging to a named card.
PROCEED = re.compile(r'Proceed', re.I)
# Collects everything a reward screen is holding. Used by both task modules, which had drifted to two
# patterns - the looser of the two also matched a bare Claim, which is a different button on some screens.
# Either l may come back as an I or a 1. On the emulator OCR reads this button as "Claim AlI" on most frames.
CLAIM_ALL = re.compile(r'Claim ?A[li1]{2}', re.I)
DO_NOT_REMIND = re.compile(r'not remind|remind me', re.I)

# The game's own Auto Mode, which plays a mode's remaining attempts out by itself. The event Supply stages and
# Boss Fight both end in this same dialog, so its wording lives here rather than in either task module.
# Anchored, because pressing Auto puts "Auto Mode Preparation" on screen and an unanchored pattern would then
# match the title of the dialog it just opened rather than the button.
AUTO = re.compile(r'^Auto$', re.I)
AUTO_DIALOG = re.compile(r'Number of Auto Battles', re.I)
ITEMS_OBTAINED = re.compile(r'Items Obtained', re.I)
# Sets the battle count to the most the remaining Expenditure allows. Unlabelled, so clicked by position.
MAX_BATTLES = (0.653, 0.518)
# The Android dialog is wider, and the PC point lands on its plus button, which adds one battle. Measured off a 1920x1080 MuMu capture.
ANDROID_MAX_BATTLES = (0.691, 0.521)

# What the end of a run of auto battles can look like. The reward summary is the expected outcome, but the
# click-anywhere overlay is what actually blocks progress, and it is not always preceded by a title the poll
# can see - so either one counts as done.
BATTLES_DONE = [ITEMS_OBTAINED, CLICK_ANYWHERE]

# Dismissable overlays that sit on top of whatever screen we actually want.
POP_UPS = [
    CLICK_ANYWHERE,
    re.compile(r'anywhere to (exit|close|continue)', re.I),
    re.compile(r'New Cycle', re.I),
]

# Labels down the right edge of the home screen. Anchored on single distinctive words because English OCR splits multi-word labels into separate boxes far
# more often than Chinese does.
MAIN_SCREEN_LABELS = [
    CAMPAIGN,
    re.compile(r'Refitting', re.I),
    CREW_DECK,
    re.compile(r'Recruitment', re.I),
    SHOP,
]

# Buttons that clear a blocking dialog on the way back to the home screen.
MAIN_SCREEN_BLOCKERS = [
    re.compile(r'Click to Start', re.I),
    CLICK_ANYWHERE,
    CANCEL,
]

# Walking out of the Crew Deck raises a confirmation ("Do you wish to leave the Crew Deck?") that
# Escape does not dismiss - it has to be answered or the way home is blocked. Kept loose because OCR
# splits long sentences. `is_main` only acts on it when a Confirm button is on screen too.
LEAVE_PROMPT = re.compile(r'leave|exit|quit', re.I)

# Longest a home-screen menu entry can be. Loading screens describe the ship in prose that names the very
# same places - "...Engine Room, Refitting Room, a Crew Deck, Lounge and other..." - which otherwise
# satisfies the home-screen check and makes the bot think it has arrived. Menu entries are short and
# standalone. Sentences are neither.
MAX_MENU_LABEL = 16


# An "n of m" counter. The game uses this shape everywhere - a station's daily uses, a card's reward
# progress, a stage's clear count - so it lives here rather than being restated per screen.
COUNTER = re.compile(r'(\d+)\s*/\s*(\d+)')

# How far below a heading to look for the counters belonging to it, as a fraction of frame height. Small
# on purpose: cards stack their own headings only a little further down, and reading the next one's
# numbers would answer a different question than the one asked.
COUNTER_BAND = 0.06

# How far left of its heading a counter may start, as a fraction of frame width. A row belongs to the
# heading above it and lines up with it, while the screen's own sidebar sits further left at the same
# height - "Attempts: 3/3" is level with the Breakthrough card's reward row - and would otherwise win
# on being leftmost.
COUNTER_LEFT_TOLERANCE = 0.02

# Vertical extent of the bottom navigation bar, as a fraction of frame height.
NAV_STRIP_TOP = 0.86

# Most screens carry a home button in the top-left, immediately right of the Back arrow. It jumps
# straight to the home screen, where backing out has to unwind one screen at a time. Unlabelled, so it
# has to be clicked by position. On the home screen itself that spot is empty, so a stray press is safe.
HOME_BUTTON = (0.076, 0.048)

# An emulator draws the same screens as the PC at this size, which is what every position here was measured on.
ANDROID_SIZE = (1920, 1080)
ANDROID_DPI = 240

# The Android client draws its home button and the Crew Deck's map button away from the PC spots. Measured off 1920x1080 MuMu captures.
ANDROID_HOME_BUTTON = (0.098, 0.060)
ANDROID_MAP_ICON = (0.159, 0.060)

# Android has no WASD. The Crew Deck has a joystick in the bottom-left instead, held down and pushed to walk. `STICK_THROW` is a fraction of the
# frame height, the 180px that walked the character in testing.
STICK_CENTRE = (0.155, 0.758)
STICK_THROW = 0.167
STICK_DIRECTIONS = {'w': (0, -1), 'a': (-1, 0), 's': (0, 1), 'd': (1, 0)}

# The wait between touching the stick and dragging it. With none, both can land in one game frame, which reads as a touch that never moved and the
# character stays put.
STICK_SETTLE = 0.1

# Where a dialog in the middle of the screen keeps its text and buttons. Deeper than `box.center`, which ends at 0.75 and so misses the Android
# client's Confirm at 0.75.
CENTRE_DIALOG = (0.25, 0.25, 0.75, 0.82)

# `click_box_by_match_position` presses this far down from a label's top edge at most. Android read the Commissions tab row as one box 89px tall,
# from 23 down, against text centred on 74, so the press landed above the tabs.
WORD_HEIGHT = 30 / 1080

# How long to give the home button before falling back to backing out with Escape, and how often to look.
# The timeout is short on purpose: when the button does not take, waiting on it just looks like the bot
# has hung. The interval matters because every look costs up to three OCR passes - polling flat out
# spends the whole window re-reading a screen that is not going to change until something is pressed.
HOME_BUTTON_TIME_OUT = 3
HOME_BUTTON_CHECK_INTERVAL = 1

# How many times the home button is pressed, every time, before the screen is checked at all. A flow that
# ends on a reward screen leaves an overlay sitting over the page, and the first press is spent dismissing
# that rather than reaching home, so a single press reads as a dead button on screens where it would have
# worked. Unconditional because checking between the presses only spends the check's own window watching a
# screen that has not moved, and a spare press on the home screen lands on empty space.
HOME_BUTTON_PRESSES = 2

# Per-look timeout when clearing overlays, and how long a match must hold before it is acted on. Both
# small: overlays appear immediately once the screen they belong to is up, so a longer wait only delays
# the discovery that there are none left.
POP_UP_CHECK_TIME_OUT = 2
POP_UP_SETTLE = 1
POP_UP_AFTER_CLICK = 1.5

# How a task begins: how long to keep looking for the home screen, and how long a sighting must hold.
# Generous, because this runs once and the game may still be loading when the button is pressed.
START_TIME_OUT = 90
START_RECHECK = 2

# How long to wait between finding a button and pressing it. Buttons are drawn while their page is still
# animating in and are not live yet, so a press sent the moment the text appears is accepted by nothing and
# the screen stays where it was. Applies to every press made by text - pass `pause=0` for a button on a
# screen that is already still.
#
# A plain wait, deliberately, rather than the framework's `settle_time`. Settling demands the text be found
# on every pass for the whole second and starts over on any miss, and this game's OCR drops a word often
# enough that a button plainly on screen can never settle - which turned Claim All on the Crystal
# Collection screen into a five-second timeout on a screen that had been showing it the whole time.
BUTTON_PAUSE = 1

# How long to let a page finish drawing once it has been recognised, before anything is read off it. An
# arrival check returns on the first word to appear, which says the page is arriving - not that it is
# there. A run once read the event's ticket corner 18ms after arrival, while the event's own name was
# still materialising a few letters at a time, and took the half-drawn counter for an empty one.
PAGE_DRAW_PAUSE = 1

# Pressing a button on a page that is still animating in. Defaults for `press_until`: how many presses to
# make, and how long to give the screen each one should open to appear before calling that press swallowed.
PRESS_ATTEMPTS = 3
PRESS_ARRIVAL_TIME_OUT = 6

# Where a poll starts before backing off toward its caller's interval.
POLL_MIN_INTERVAL = 1

# How long to keep trying to put the cursor back after Windows refused, and how often. Bounded, because
# by the time this is reached the action it belonged to has already happened - only the cursor is owed.
CURSOR_RESTORE_SECONDS = 15
CURSOR_RESTORE_INTERVAL = 0.5

# Seconds a key is held before the Log row says how long, since a walk holds its keys and a menu only taps them.
HELD_KEY = 0.3

# Where `dump_screen` keeps its frames. Deliberately not the screenshots folder, which the framework
# empties on every start - a frame saved to diagnose a problem is worthless if the next run deletes it
# before it can be looked at, which is exactly what happened to the first one saved here.
DUMP_FOLDER = 'debug_frames'

# What a flow's Info row reads before and while it runs. Every flow gets its row at Start, so the table is its full height from the first frame and a
# finished run still shows which flows never got a turn.
WAITING = 'Waiting'
RUNNING = 'Running'
# The one ending without a color of its own. The others are `src.info_table`'s.
STOPPED = 'Stopped'
# The framework's own rows: the last logged line, and the method name upstream's tasks write. The flow rows say the latter in English already.
LOG = 'Log'
CURRENT_TASK = 'current_task'
# What the Log row holds until the first line is logged, so it is seeded above the flow rows rather than appended below them.
UNREAD = '-'
# How a composed run's flows have ended so far, counted by the words above, such as "3 done, 1 failed".
SUMMARY = 'Summary'
# A single-flow task's row for how its flow ended, in place of a row named after the flow.
RESULT = 'Result'
# A count two single-flow tasks show, one daily and one weekly.
REWARDS_AT_START = 'Rewards at start'
# How long the last run took, drawn at the top once it ends. The header shows the live clock while a run is going, and drops it the moment it stops.
ELAPSED = 'Time Elapsed'
# The game's orange, on a shop tab badge and a cleared stage's check. It averages (32, 109, 240) in BGR.
TAB_BADGE_COLOUR = {'r': (200, 255), 'g': (70, 150), 'b': (0, 70)}


def first_counter(name):
    """Read the first "n of m" counter out of a piece of text.

    Deliberately not a whole-string match. OCR merges a row of counters into a single box - the Breakthrough card's three come back as
    "24/24 112/112 m168/168", complete with a stray character where an icon was - so the first counter has to be picked out of the text rather than the text
    being a counter on its own. Callers keep the wrong counters out by position, not by being strict here.

    Args:
        name: The detected text.

    Returns:
        A (done, total) pair, or None when there is no counter in the text.
    """
    match = COUNTER.search(name)
    return (int(match.group(1)), int(match.group(2))) if match else None


def is_menu_label(name):
    """Whether an OCR result looks like a menu entry rather than a sentence mentioning one.

    Args:
        name: The detected text.

    Returns:
        True when the text is short and free of sentence punctuation.
    """
    return len(name) <= MAX_MENU_LABEL and not any(character in name for character in ',.')


def clock(seconds):
    """Format a duration the way the framework's header clock does. Its `format_elapsed` lives in the Qt shell, which task code stays out of.

    Args:
        seconds: The duration. Negative values read as zero.

    Returns:
        `mm:ss`, or `h:mm:ss` from one hour.
    """
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


def sentence(line):
    """Give a log line the capital and full stop it needs to sit beside others in one Info row.

    Args:
        line: A logged line, which may start lowercase or end without punctuation.

    Returns:
        The line with its first letter upper-cased and a full stop added when it ends without one.
    """
    line = line.strip()
    if not line:
        return line
    line = line[0].upper() + line[1:]
    return line if line[-1] in '.!?' else line + '.'


class BaseGlobalTask(BaseGfTask):
    """Base for tasks that drive the Global (English) client.

    Inherits the language-independent machinery from `BaseGfTask` - HSV isolation, the numeric regexes, screenshot and debug plumbing - and replaces every
    method that compares against hardcoded Simplified Chinese with one that matches English on-screen text directly.
    """

    # Whether the last flow deliberately stopped somewhere other than the home screen, so the flow behind it
    # could start from there. Set by `stop_flow`, cleared by everything that reaches home. A flag rather than
    # a look at the screen, because the answer is already known and a look costs an OCR pass and two template
    # matches on every run of every task, including the ones where no flow can park at all.
    parked = False

    # The desktop-notification lines logged by the flow that is running, for its Info row. None between flows, so a run's own closing line is not
    # credited to whichever flow ran last.
    flow_lines = None

    # Whether the running flow gave up through `stop_flow`, which makes its row read Ended early rather than Done.
    flow_ended_early = False

    # The `FLOWS` table given to `register_flows`, for the rows shown before a run.
    flows = ()

    # True on a task that runs one flow, which shows that flow's counts as rows of their own.
    tally_rows = False

    # How the last flow ended, for the Summary row.
    flow_status = DONE

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Opting out of the reverse OCR translation

    def fix_texts(self, detected_boxes):
        """Normalise OCR results without rewriting them into Chinese.

        The `i18n/*/ocr.po` catalogs map English game text back onto the Chinese literals the CN tasks compare against. Global tasks match English directly,
        so that rewrite has to not happen here. The framework calls this through `self`, so overriding it opts this task out without touching global state -
        the CN tasks, `DiagnosisTask` and the existing tests all keep their translation. Runtime `add_text_fix` entries still apply.

        Args:
            detected_boxes: Boxes straight off the OCR engine, modified in place.
        """
        for detected_box in detected_boxes:
            detected_box.name = detected_box.name.strip()
            if fix := self.executor.text_fix.get(detected_box.name):
                detected_box.name = fix

    def fix_match_regex(self, match):
        """Pass match patterns through untouched.

        The base implementation translates regex patterns through the same reverse catalog, which would corrupt the English patterns used here.

        Args:
            match: Whatever was passed as `match=`.

        Returns:
            `match`, unchanged.
        """
        return match

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Surviving the cursor being fought over

    def despite_cursor_error(self, action, label, /, *args, **kwargs):
        """Run an interaction, surviving Windows refusing to move the cursor.

        The Genshin interaction can move the real cursor around each action. `SetCursorPos` fails when something else holds the input queue, which is
        exactly what happens when the mouse is in use while the bot runs, and the whole task dies on an error that has nothing to do with the game.
        Upstream's input safety patch now swallows the failing restore itself, so this is the fallback for whatever still gets through.

        The action itself is not repeated, since it may already have landed. Doing it again would press twice - a walk that goes too far, or a stage
        clicked when it was not meant to be - while letting it through at worst loses one, which shows up as a step that did not take and says so.

        Args:
            action: The bound superclass method to call.
            label: What to call it in the log. Positional-only, along with `action`, because the wrapped methods take arguments of their own that would
                otherwise bind to these - `click` has its own `name`, and passing it used to raise instead of clicking.
            *args: Positional arguments for `action`.
            **kwargs: Keyword arguments for `action`.

        Returns:
            Whatever `action` returned, or None when the cursor move was refused.
        """
        try:
            return action(*args, **kwargs)
        except pywintypes.error as error:
            self.log_info(f'{label}: Windows would not move the cursor ({error.funcname}), recovering')
            self.recover_cursor(label)
            return None

    def recover_cursor(self, label):
        """Undo what a refused cursor move left behind.

        Two things are owed. First, input may still be blocked: an unpatched framework blocks it for the length of a click and unblocks it only after
        putting the cursor back, so when that throws, the keyboard and mouse stay frozen until the app exits. Upstream's input safety patch no
        longer blocks at all, but it is released first and unconditionally anyway, since unblocking input that is not blocked does nothing.

        Second, the cursor is wherever the bot left it rather than where its owner left it. That is retried rather than given up on, because the reason it
        failed - the mouse being in use - passes on its own. It is not retried forever, and failing to restore it is not raised: the action it belonged to
        already happened, so there is nothing to abort.

        Args:
            label: What to call the interaction in the log.
        """
        interaction = self.executor.interaction
        if unblock := getattr(interaction, 'unblock_input', None):
            unblock()
        position = getattr(interaction, 'cursor_position', None)
        if not position:
            return
        deadline = time.time() + CURSOR_RESTORE_SECONDS
        while time.time() < deadline:
            try:
                win32api.SetCursorPos(position)
                return
            except pywintypes.error:
                self.sleep(CURSOR_RESTORE_INTERVAL)
        self.log_info(f'{label}: the cursor could not be put back within {CURSOR_RESTORE_SECONDS}s, leaving it where it is')

    def send_key(self, key, *args, **kwargs):
        """Send a key, naming it on the Log row and surviving the cursor being fought over.

        Args:
            key: The key.
            *args: Passed through, the first being how long to hold the key.
            **kwargs: Passed through.

        Returns:
            Whatever the base implementation returned, or None when the cursor move was refused.
        """
        held = kwargs.get('down_time', args[0] if args else 0)
        self.log_info(f'Holding {str(key).upper()} for {held}s' if held >= HELD_KEY else f'Pressing {str(key).title()}')
        name = str(key).lower()
        if (name in STICK_DIRECTIONS or name == 'm') and self.is_adb():
            if name == 'm':
                self.click_relative(*ANDROID_MAP_ICON)
            else:
                self.push_stick(STICK_DIRECTIONS[name], held)
            self.sleep(kwargs.get('after_sleep', 0))
            return True
        return self.despite_cursor_error(super().send_key, 'send_key', key, *args, **kwargs)

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Standing in for the keyboard on an emulator

    def push_stick(self, direction, seconds):
        """Hold the Crew Deck joystick one way, then let go.

        One `input motionevent` shell script, which on Android 12 adds almost nothing to the hold. The same walk timings as the PC reach every Crew
        Deck station.

        Args:
            direction: The `(x, y)` step from `STICK_DIRECTIONS`.
            seconds: How long to hold the stick.
        """
        x, y = round(STICK_CENTRE[0] * self.width), round(STICK_CENTRE[1] * self.height)
        throw = STICK_THROW * self.height
        to_x, to_y = round(x + direction[0] * throw), round(y + direction[1] * throw)
        self.adb_shell(f'input motionevent DOWN {x} {y}; sleep {STICK_SETTLE}; input motionevent MOVE {to_x} {to_y}; sleep {seconds}; input motionevent UP {to_x} {to_y}')

    def pick(self, pc, android):
        """Choose between the value measured on the PC and the one measured on an emulator.

        Args:
            pc: What the PC client needs.
            android: What the Android client needs.

        Returns:
            `android` on an emulator, else `pc`.
        """
        return android if self.is_adb() else pc

    def click_with_key(self, hold_key, result, delay1=1, delay2=0.5, after_sleep=0):
        """Click while holding a modifier. An emulator has no hidden cursor to bring up, so there it is a plain tap.

        Args:
            hold_key: The modifier to hold on the PC.
            result: What to click.
            delay1: Seconds the modifier is held on the PC.
            delay2: Seconds between pressing the modifier and clicking on the PC.
            after_sleep: Seconds to wait afterwards.
        """
        if self.is_adb():
            self.click(result, after_sleep=after_sleep)
            return
        super().click_with_key(hold_key, result, delay1=delay1, delay2=delay2, after_sleep=after_sleep)

    def check_display(self):
        """Stop the run when the emulator is not at the size and density the positions were measured on. Does nothing on the PC.

        Raises:
            RuntimeError: The emulator is at another size or density.
        """
        if not self.is_adb():
            return
        # An override is printed after the physical value, so the last one wins. MuMu reports the size in portrait.
        sizes = re.findall(r'(\d+)x(\d+)', self.adb_shell('wm size'))
        width, height = sorted(map(int, sizes[-1]), reverse=True)
        dpi = int(re.findall(r'\d+', self.adb_shell('wm density'))[-1])
        if (width, height) != ANDROID_SIZE or dpi != ANDROID_DPI:
            raise RuntimeError(f'Set the emulator to 1920x1080 at 240 DPI. It is at {width}x{height}, {dpi} DPI.')

    def click(self, *args, **kwargs):
        """Click, saying where on the Log row and surviving the cursor being fought over.

        Args:
            *args: Passed through.
            **kwargs: Passed through.

        Returns:
            Whatever the base implementation returned, or None when the cursor move was refused.
        """
        x, y = (*args, 0, 0)[:2] if args else (kwargs.get('x', 0), kwargs.get('y', 0))
        # A `Box` or a fraction of the screen comes back through here as pixels, so only that pass is logged.
        if not isinstance(x, (Box, list)) and (x >= 1 or y >= 1):
            name = kwargs.get('name')
            self.log_info(f'Clicking "{name}"' if name else f'Clicking at ({x / self.width:.3f}, {y / self.height:.3f})')
        return self.despite_cursor_error(super().click, 'click', *args, **kwargs)

    def wait_click_ocr(self, *args, after_sleep=0, pause=BUTTON_PAUSE, **kwargs):
        """Press a button by its text, waiting a beat after finding it so the press is not sent the moment it appears.

        Reimplemented rather than delegated because the framework presses as soon as the text is read and offers no hook in between. See `BUTTON_PAUSE` for
        why this is a plain wait and not the framework's `settle_time`.

        Args:
            *args: Passed to `wait_ocr`.
            after_sleep: Seconds to wait after pressing.
            pause: Seconds to wait between finding the text and pressing it.
            **kwargs: Passed to `wait_ocr`.

        Returns:
            The boxes that were found, or None when the text never appeared.
        """
        found = self.wait_ocr(*args, **kwargs)
        if not found:
            self.log_debug(f'nothing matching {kwargs.get("match")} to press')
            return None
        self.sleep(pause)
        self.click_box(found, after_sleep=after_sleep)
        return found

    def swipe(self, *args, **kwargs):
        """Swipe, surviving the cursor being fought over.

        `swipe_relative` goes through here too, so scrolling a map is covered as well.

        A swipe needs more than the cursor put back. It presses the button, moves, and releases, each through the same call that can be refused, and a
        refusal on the way in unwinds past the release - leaving the button held, which turns every later click into a drag. The release is reissued here
        rather than in `recover_cursor`, because a click that failed the same way has already released and would not survive a second one.

        Args:
            *args: Passed through.
            **kwargs: Passed through.

        Returns:
            Whatever the base implementation returned, or None when the cursor move was refused.
        """
        self.log_info('Swiping')
        try:
            return super().swipe(*args, **kwargs)
        except pywintypes.error as error:
            self.log_info(f'swipe: Windows would not move the cursor ({error.funcname}), releasing the button and recovering')
            self.release_mouse()
            self.recover_cursor('swipe')
            return None

    def release_mouse(self):
        """Let go of the mouse button after a swipe was interrupted part way through."""
        release = getattr(self.executor.interaction, 'mouse_up', None)
        if not release:
            return
        try:
            release()
        except pywintypes.error as error:
            self.log_info(f'the mouse button could not be released ({error.funcname})')

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Clicking

    @property
    def nav_strip(self):
        """Full-width box covering just the bottom navigation bar.

        Kept full width on purpose. OCR often returns two adjacent nav buttons as a single box (`Voyage Formation`), and clipping horizontally would cut the
        merged label that `click_ocr_word` needs in order to aim. Trimming vertically is free and drops most of the pixels.

        Returns:
            A `Box` spanning the frame width across the nav bar's height.
        """
        return self.box_of_screen(0, NAV_STRIP_TOP)

    def click_ocr_word(self, match, box=None, time_out=5, after_sleep=0, pause=BUTTON_PAUSE, raise_if_not_found=False):
        """Click a word, even when OCR merged it into a box with its neighbour.

        English labels sit close together on the bottom nav, and OCR regularly returns two adjacent buttons as one box - `Voyage Formation`, or
        `Commissions Platoon`. The usual `wait_click_ocr` clicks the centre of such a box, which lands between the two buttons and hits neither. This aims at
        the matched word's own share of the box instead. Use it for anything on the bottom nav.

        Args:
            match: Pattern to look for.
            box: Region to search in.
            time_out: Seconds to wait for the text to appear.
            after_sleep: Seconds to wait after clicking.
            pause: Seconds to wait between finding the text and pressing it.
            raise_if_not_found: Raise instead of returning None when the text never appears.

        Returns:
            The box that was clicked, or None when nothing matched.
        """
        result = self.wait_ocr(match=match, box=box, time_out=time_out, raise_if_not_found=raise_if_not_found)
        if not result:
            return None
        # The same beat `wait_click_ocr` waits, and for the same reason - this is a press like any other.
        self.sleep(pause)
        if self.is_adb() and result[0].height > (line := int(WORD_HEIGHT * self.height)):
            # Trimmed to the middle of the label, since the press is measured from the top.
            word = result[0]
            result = [Box(word.x, word.y + (word.height - line) // 2, word.width, line, name=word.name)]
        self.click_box_by_match_position(result, match, after_sleep=after_sleep)
        return result[0]

    def wait_page(self, match, box=None, time_out=0, pause=PAGE_DRAW_PAUSE, log=False):
        """Wait for a page to arrive, then let it finish drawing before anything is read off it.

        Use this wherever the next thing to happen is a read. `wait_ocr` on its own returns on the first word to appear, which is the right answer to "is
        this the page?" and the wrong one to "is the page ready to be read?".

        Args:
            match: Pattern, or list of patterns, that the page carries.
            box: Where to look.
            time_out: Seconds to wait for the page.
            pause: Seconds to let it draw once it is recognised.
            log: Log what was read.

        Returns:
            The boxes that matched, or None when the page never arrived.
        """
        found = self.wait_ocr(match=match, box=box, time_out=time_out, log=log)
        if not found:
            return None
        self.sleep(pause)
        return found

    def press_until(self, press, arrival, box=None, attempts=PRESS_ATTEMPTS, time_out=PRESS_ARRIVAL_TIME_OUT, pause=PAGE_DRAW_PAUSE, what=''):
        """Press a button until the screen it opens actually comes up.

        A page still animating in draws its buttons before they are live, so the press is accepted by nothing and the screen stays where it was. One press
        is therefore not proof of arrival, and a flow that took it as proof carried on reading the page it had meant to leave - which is how a run once read
        the Story map's stage codes after pressing Supply, and how the shop was claimed from its landing page after pressing a category.

        Read arrival off something the new screen carries whether or not there is anything on it to act on, so it says the screen is up without also saying
        something about what is on it.

        Args:
            press: Called to press the button once. Whatever it returns is only checked for truth - falsy means the button is not there at all, which is a
                different screen rather than a press worth repeating, so it ends the attempt.
            arrival: Pattern, or list of patterns, that the screen being opened carries.
            box: Where to look for `arrival`.
            attempts: How many presses to make before giving up.
            time_out: Seconds to wait for `arrival` after each press.
            pause: Seconds to let the screen draw once it is up, since callers read it straight away.
            what: Named in the log line written when a press does not take.

        Returns:
            True once the screen is up, False when it was never reached.
        """
        for _ in range(attempts):
            if not press():
                return False
            if self.wait_page(arrival, box=box, time_out=time_out, pause=pause):
                return True
            self.log_info(f'the {what} press did not take, the page is probably still animating in')
        return False

    def poll_ocr(self, match, box=None, time_out=60, interval=5):
        """Watch for text over a long stretch without pinning the CPU.

        `wait_ocr` re-captures and re-OCRs with no gap between attempts, which is right for a button that should already be there and wasteful for something
        minutes away - the in-game Loop finishing, for instance. This trades a little latency for roughly two orders of magnitude fewer OCR calls.

        Args:
            match: Pattern to look for.
            box: Region to search in.
            time_out: Seconds to keep watching.
            interval: Seconds between checks.

        Returns:
            The matching boxes, or None if the text never appeared.
        """
        deadline = time.time() + time_out
        checks = 0
        # Start responsive and back off. Some of these waits end almost immediately - an auto battle
        # sweep resolves in seconds - and a fixed long interval would sit through that for no reason,
        # while a fixed short one would be wasteful across the many minutes a Loop can take.
        wait = POLL_MIN_INTERVAL
        while time.time() < deadline:
            if found := self.ocr(match=match, box=box):
                return found
            checks += 1
            # Logged because a silent wait is indistinguishable from a hang.
            if checks % 6 == 0:
                self.log_info(f'still waiting, {int(deadline - time.time())}s left')
            self.sleep(min(wait, max(0, deadline - time.time())))
            wait = min(wait * 2, interval)
            self.next_frame()
        return None

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Navigation

    def dump_screen(self, label):
        """Log every line of text on screen and save the frame beside it.

        For screens whose wording is not yet known. A run's log then carries the exact strings to match on, rather than them being guessed at from the
        Chinese. Left in the code afterwards, because the next unknown screen needs the same thing.

        Args:
            label: Name for the screenshot file, and the prefix on each logged line.
        """
        self.screenshot(label)
        self.keep_frame(label)
        try:
            boxes = self.ocr(log=True)
        except AttributeError:
            self.log_info(f'{label}: capture returned an empty frame, nothing to read')
            return
        self.log_info(f'{label}: {len(boxes)} line(s) on screen')
        for box in boxes:
            self.log_info(f'{label}: "{box.name}" at ({box.x}, {box.y}) {box.width}x{box.height}')

    def click_card_button(self, title, button, box=None, after_sleep=2, boxes=None):
        """Click the button belonging to one card in a stacked list.

        Regular Commissions lists its modes as full-width cards, each with its own identically-labelled button - Boundary Push shows a `Proceed` on both the
        Breakthrough card and the Phase Clash card below it. Matching on the button alone picks whichever OCR happened to return first, which is a coin flip
        between the mode we want and one we do not. A card's title always sits above its own button, and the next card's title sits below it, so the first
        button under the title is that title's button.

        Args:
            title: Pattern identifying the card.
            button: Pattern identifying the button, which repeats on every card.
            box: Region to search in, defaulting to the whole frame.
            after_sleep: Seconds to wait after clicking.
            boxes: Text already read off this frame. Pass it when the caller has read the screen already, so the same pixels are not put through OCR
                twice. Ignored if the screen has changed since - it has not been re-read.

        Returns:
            The button box that was clicked, or None when the card or its button was not found.
        """
        if boxes is None:
            boxes = self.ocr(box=box, log=True)
        found = self.find_boxes(boxes, match=title)
        if not found:
            return None
        below = sorted([candidate for candidate in self.find_boxes(boxes, match=button) if candidate.y > found[0].y], key=lambda candidate: candidate.y)
        if not below:
            return None
        self.click(below[0], after_sleep=after_sleep)
        return below[0]

    def read_counter_under(self, label, box=None, band=COUNTER_BAND, boxes=None):
        """Read the leftmost "n of m" counter sitting just below a heading.

        Cards put a row of counters under a heading and only the first of them says whether anything is left. OCR returns them in no dependable order, so
        they are picked by position - on the line below the heading, leftmost first - the same way `click_card_button` picks a button.

        Args:
            label: Pattern identifying the heading.
            box: Region to search in, defaulting to the whole frame.
            band: How far below the heading to look, as a fraction of frame height.
            boxes: Text already read off this frame, to save reading it again.

        Returns:
            A (done, total) pair, or None when the heading or any counter under it was not found.
        """
        if boxes is None:
            boxes = self.ocr(box=box, log=True)
        found = self.find_boxes(boxes, match=label)
        if not found:
            return None
        heading = found[0]
        limit = heading.y + self.height * band
        left = heading.x - self.width * COUNTER_LEFT_TOLERANCE
        under = [candidate for candidate in boxes
                 if heading.y < candidate.y <= limit and candidate.x >= left and first_counter(candidate.name)]
        if not under:
            return None
        return first_counter(min(under, key=lambda candidate: candidate.x).name)

    def keep_frame(self, label):
        """Save the current frame somewhere a restart will not delete it.

        Args:
            label: Used in the filename.
        """
        frame = self.frame
        if frame is None:
            return
        os.makedirs(DUMP_FOLDER, exist_ok=True)
        path = os.path.join(DUMP_FOLDER, f'{label}_{int(time.time())}.png')
        try:
            cv2.imwrite(path, frame)
            self.log_info(f'{label}: frame kept at {path}')
        except Exception as error:
            self.log_info(f'{label}: could not keep the frame ({error})')

    def read_enlarged(self, band, zoom):
        """OCR a region after enlarging it, for text too small to be detected at its own size.

        The detector looks for lines of text, and a glyph only a few pixels across does not look like one. It is missed outright in a crop, because a crop
        is resized down before detection, and found only about half the time in a whole frame. Enlarging the region first and handing that over as the frame
        gives the detector something the size of ordinary on-screen text.

        Args:
            band: The `Box` to read.
            zoom: How much to enlarge it by.

        Returns:
            The text found, or an empty list.
        """
        frame = self.frame
        if frame is None:
            return []
        height, width = frame.shape[:2]
        if not (0 <= band.x and 0 <= band.y and band.x + band.width <= width and band.y + band.height <= height):
            self.log_info(f'the band {band.x},{band.y} {band.width}x{band.height} does not fit a {width}x{height} frame, nothing read')
            return []
        crop = frame[band.y:band.y + band.height, band.x:band.x + band.width]
        enlarged = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        return [box.name for box in self.ocr(frame=enlarged, log=True)]

    def run_auto_battles(self, time_out):
        """Spend the attempts on the screen that is up through the game's own Auto Mode.

        The event Supply stages and Boss Fight both end here: Auto in the bottom right opens a dialog, the unlabelled control on its right fills in the most
        attempts the remaining Expenditure allows, and Confirm commits them.

        The battles then play out in real time, which is why the end of them is polled for rather than waited on. `wait_pop_up` cannot do that job - it gives
        each look two seconds and stops at the first one that finds nothing, so asking it to sit through a run of battles returns straight away and leaves
        the caller pressing buttons into a live fight.

        Args:
            time_out: Seconds to let the battles run before giving up on them.

        Returns:
            True once the battles have run and their reward screens have been cleared.
        """
        if not self.wait_click_ocr(match=AUTO, box=self.box.bottom_right, time_out=5):
            self.log_info('found no Auto button on this screen')
            return False
        if not self.wait_ocr(match=AUTO_DIALOG, box=self.box_of_screen(*CENTRE_DIALOG), time_out=5):
            self.log_info('the Auto Mode dialog did not open')
            return False
        # Take the maximum the remaining Expenditure allows. Missing this button costs a smaller run, not a
        # wrong one, so it is not worth failing over. Nothing waits on it either, because it only changes a
        # number on a dialog that is already up.
        self.click_relative(*self.pick(MAX_BATTLES, ANDROID_MAX_BATTLES), after_sleep=1)
        if not self.wait_click_ocr(match=CONFIRM, box=self.box_of_screen(*CENTRE_DIALOG), time_out=5):
            self.log_info('could not confirm the auto battles')
            return False
        # Whole frame rather than a region: the summary title sits at the top and the overlay prompt at the
        # bottom, and either can be the thing on screen when the battles end.
        if not self.poll_ocr(BATTLES_DONE, time_out=time_out, interval=5):
            self.log_info(f'auto battles did not finish within {time_out}s')
            return False
        self.log_info('auto battles finished, clearing the reward screens')
        # A multi-battle run stacks several reward screens, so this clears more than one.
        self.wait_pop_up(time_out=20, count=4)
        return True

    def open_regular_commissions(self):
        """Navigate home -> Commissions -> Regular Commissions.

        Both clicks go through `click_ocr_word`, because OCR merges neighbours on both screens. The bottom nav comes back as `Commissions Platoon`, and the
        tab row along the top comes back as one box reading `Regular Commissions Journey Witness Journey Milestone` - clicking its centre opens Journey
        Witness, the middle tab. The screen opens on Daily Quests, so the tab has to be selected explicitly.

        Returns:
            True when the Regular Commissions tab opened, False when it could not be reached.
        """
        # No sleeps: every caller follows this with a wait for its own entry, and the second click waits for
        # the tab row the first opens. `pause=0` because the home screen was already still.
        self.click_ocr_word(COMMISSIONS, box=self.nav_strip, pause=0, raise_if_not_found=True)
        return bool(self.click_ocr_word(REGULAR_COMMISSIONS, box=self.box.top, time_out=10))

    def open_commission_mode(self, match):
        """Select a mode in the Regular Commissions rail, walking the navigation only when its entry is not already on screen.

        Every mode shares the one rail, so a flow that ends on another mode's card is already looking at the next flow's entry. Probing for it costs a
        single OCR pass and saves the whole home -> Commissions -> Regular Commissions walk, which is about eight seconds of clicks and their sleeps. The
        probe is one read rather than a short `wait_ocr`, which would spend its whole budget re-reading a screen that answered on the first pass.

        Args:
            match: Pattern naming the mode's entry in the rail.

        Returns:
            True once the entry has been clicked, False when it could not be reached.
        """
        if showing := self.ocr(match=match, box=self.box.left):
            self.click(showing[0], after_sleep=2)
            return True
        if not self.open_regular_commissions():
            return False
        return bool(self.wait_click_ocr(match=match, box=self.box.left, time_out=5, after_sleep=2))

    def is_main(self, recheck_time=0.0, esc=True):
        """Decide whether the home screen is showing.

        Two independent signals are pooled: the right-hand menu labels, and the two home-only icons. Requiring a quorum of two keeps a single OCR misread or
        a partly faded label from flipping the answer.

        The screen is read once and then searched three times in memory. Reading each region separately cost three model runs over 1.25 frames of
        overlapping pixels, on the one path that repeats - `go_home` polls this and runs about ten times in a daily pass.

        Args:
            recheck_time: Unused here, kept for signature parity with the CN base.
            esc: Send Escape when the screen is unrecognised, to back out of wherever we are.

        Returns:
            True on the home screen, False when a blocking dialog was cleared, None when the screen is simply not recognised.
        """
        screen = self.ocr(log=True)
        labels = [box for box in self.find_boxes(screen, match=MAIN_SCREEN_LABELS, boundary=self.box.right) if is_menu_label(box.name)]
        feature_boxes = []
        for feature in [fL.dog_icon, fL.message_icon]:
            if result := self.find_one(feature, vertical_variance=0.002, horizontal_variance=0.002):
                feature_boxes.append(result)
        total = len(labels) + len(feature_boxes)
        self.log_info(f'is main ocr={len(labels)} features={len(feature_boxes)} total={total}')
        if total >= 2:
            return True
        # Answer the leave-the-Crew-Deck confirmation rather than pressing Escape at it forever. Both the
        # prompt and a Confirm button have to be present, so an ordinary screen that happens to contain
        # the word "exit" is not mistaken for a dialog.
        centre = self.find_boxes(screen, boundary=self.box_of_screen(*CENTRE_DIALOG))
        if self.find_boxes(centre, match=LEAVE_PROMPT) and (confirm := self.find_boxes(centre, match=CONFIRM)):
            self.log_info('answering a leave-screen confirmation')
            self.click(confirm[0], after_sleep=2)
            return False
        if blockers := self.find_boxes(screen, match=MAIN_SCREEN_BLOCKERS, boundary=self.box.bottom):
            self.click(blockers, after_sleep=2)
            return False
        if esc:
            self.back(after_sleep=2)
        self.next_frame()
        return None

    def go_home(self, time_out=30):
        """Return to the home screen, preferring the in-game home button.

        The button gets there from anywhere that has it, instead of unwinding screen by screen with Escape. Falls back to `ensure_main` when the button is
        missing or did not take, so this is never worse than backing out.

        `HOME_BUTTON_PRESSES` presses go in before anything is checked. A flow that ends on a reward screen has its first press swallowed dismissing that,
        and checking in between only spends the check's own window watching a screen that has not moved. Pressing again on the home screen is harmless -
        the button's spot is empty there.

        Args:
            time_out: Seconds the fallback gets to reach the home screen.

        Raises:
            Exception: The home screen was not reached, raised by the fallback.
        """
        self.parked = False
        home_button = self.pick(HOME_BUTTON, ANDROID_HOME_BUTTON)
        for _ in range(HOME_BUTTON_PRESSES):
            self.click_relative(*home_button, after_sleep=2)
        # Polled by hand rather than with `wait_until`, which has no gap between checks and would spend
        # the whole window hammering OCR at a screen that cannot change until something is pressed.
        deadline = time.time() + HOME_BUTTON_TIME_OUT
        while True:
            if self.is_main(esc=False):
                self.log_info('home button worked')
                return
            if time.time() >= deadline:
                break
            self.sleep(HOME_BUTTON_CHECK_INTERVAL)
        # Not an error - the button is not on every screen, and backing out always works. Logged so a
        # run makes it obvious which route was taken rather than leaving the button's usefulness assumed.
        self.log_info('home button did not reach the home screen, backing out with Escape instead')
        self.ensure_main(time_out=time_out)

    def register_flows(self, flows):
        """Turn a flow table into the task's settings: one toggle per flow, on by default, with its description.

        Args:
            flows: The module's `FLOWS` table of (config key, method name, settings text).
        """
        self.flows = flows
        self.default_config.update({key: True for key, _, _ in flows})
        self.config_description.update({key: description for key, _, description in flows})

    def info_preview(self):
        """Give the rows the Info tab shows before the task has any of its own, for `src.info_table`.

        Returns:
            The elapsed, Log and Summary rows, then a row per flow, empty or marked disabled. Empty for a task without flows.
        """
        if not self.flows:
            return {}
        rows = {key: UNREAD if self.config.get(key) else DISABLED for key, _, _ in self.flows}
        return {**dict.fromkeys((ELAPSED, LOG, SUMMARY), UNREAD), **rows}

    def run_flows(self, flows, label):
        """Run each flow whose toggle is on, in table order, starting from the home screen.

        A flow that raises is reported and stepped over rather than taking the rest of the run with it. One unreadable screen used to cost every flow behind
        it - the daily ended where it stood, with the shop, the wishlist, the event and the boundary push all still queued and none of them claimed. The
        screen goes back to home in between, since that is where the next flow starts, and a recovery that cannot get there does end the run.

        Args:
            flows: The module's `FLOWS` table.
            label: What this run is called, for the line saying it is over.
        """
        if LOG not in self.info:
            self.info_set(LOG, UNREAD)
        self.info_set(SUMMARY, UNREAD)
        for key, _, _ in flows:
            self.info_set(key, WAITING if self.config.get(key) else DISABLED)
        self.check_display()
        self.ensure_main(recheck_time=START_RECHECK, time_out=START_TIME_OUT)
        failed = []
        ended = Counter()
        for key, method, _ in flows:
            if not self.config.get(key):
                continue
            try:
                self.run_flow(key, method)
            except STOP_THE_RUN:
                raise
            except Exception as error:
                failed.append(key)
                self.log_error(f'{key} stopped early, moving on to the next flow: ', exception=error, notify=True)
                # Looked at before anything is pressed. A flow can raise while the home screen is already up -
                # one dropped OCR word is enough - and `go_home` opens with two clicks and their sleeps.
                if not self.is_main(esc=False):
                    self.go_home()
            ended[self.flow_status] += 1
            self.info_set(SUMMARY, ', '.join(f'{ended[status]} {status.lower()}' for status in (DONE, ENDED_EARLY, FAILED) if ended[status]))
        self.leave_parked_screen()
        ending = f'finished, but these stopped early: {", ".join(failed)}.' if failed else 'complete.'
        self.log_info(f'{label} {ending}', notify=True)

    def run_flow(self, key, method, row=None):
        """Run one flow and keep its Info row up to date: Running while it goes, then how it ended, how long it took, and what it reported.

        A flow that raised has the reason on a line of its own. How it ended is left in `flow_status`.

        Args:
            key: The flow's toggle name, which is also its row's name.
            method: The name of the method that performs it.
            row: The Info row to keep, or None for the one named after the flow.

        Raises:
            Exception: Whatever the flow raised, once its row says so. `run_flows` steps over it, a single-flow task lets it reach the executor.
        """
        row = row or key
        self.info_set(row, RUNNING)
        self.flow_lines = []
        self.flow_ended_early = False
        started = time.monotonic()
        status, reason = DONE, ''
        try:
            getattr(self, method)()
            if self.flow_ended_early:
                status = ENDED_EARLY
        except STOPPED_BY_USER:
            status = STOPPED
            raise
        except Exception as error:
            status = FAILED
            reason = sentence((str(error.args[0]) if error.args else '') or type(error).__name__)
            raise
        finally:
            lines = ' '.join(dict.fromkeys(filter(None, map(sentence, self.flow_lines))))
            self.flow_lines = None
            self.flow_status = status
            self.info_set(row, f'{status} in {clock(time.monotonic() - started)}' + (f': {lines}' if lines else '') + (f'\n{reason}' if reason else ''))

    def tally(self, label, value):
        """Show one of the running flow's counts as a row of its own. Does nothing on a composed run, whose flow rows say it in words.

        Args:
            label: The count's row, such as "Boxes claimed".
            value: The count as that row shows it.
        """
        if self.tally_rows:
            self.info_set(label, str(value))

    def keep_flow_line(self, message):
        """Keep a desktop-notification line for the running flow's Info row. Does nothing between flows.

        Args:
            message: The line as logged.
        """
        if self.flow_lines is not None:
            self.flow_lines.append(message)

    def notification(self, message, *args, **kwargs):
        """Raise a desktop notification as the framework does, and keep its line for the running flow's Info row.

        Both `log_info` and `log_error` reach this when `notify` is set, so it is the one place to catch the lines the user is told about.

        Args:
            message: The notified line.
            *args: Passed to the framework.
            **kwargs: Passed to the framework.
        """
        super().notification(message, *args, **kwargs)
        self.keep_flow_line(message)

    def info_set(self, key, value):
        """Set an Info row, except upstream's `current_task`, whose method names the flow rows already say in English.

        Args:
            key: The row's name.
            value: What it shows.
        """
        if key != CURRENT_TASK:
            super().info_set(key, value)

    def info_clear(self):
        """Clear the Info rows for a new run, and forget the last run's start so a task stopped while still queued has no time to stamp."""
        super().info_clear()
        self.start_time = 0

    def disable(self):
        """Stop the task, leaving the run's time as the top Info row whether it finished, was stopped, or crashed.

        Only the first call stamps. The executor disables a task again once it is already off.
        """
        if self.enabled and self.start_time:
            self.info = {ELAPSED: clock(time.time() - self.start_time), **{key: value for key, value in self.info.items() if key != ELAPSED}}
        super().disable()

    def leave_parked_screen(self):
        """Return to the home screen if the last flow deliberately stopped somewhere else.

        A flow is allowed to park on a screen the flow behind it starts from. The run as a whole has no next one to hand it to, so whatever the last flow
        left up is cleared here. Every other ending already went home, and on those this costs nothing.
        """
        if self.parked:
            self.go_home()

    def stop_flow(self, message, dump=None, home=True):
        """Say why a flow is stopping, record the screen if it was not understood, and return to the home screen.

        Covers both endings a flow has short of finishing: something could not be found, and there was nothing to do. Both want the same three steps, and
        writing them out each time made whether a frame gets saved a matter of which copy was last edited.

        Args:
            message: What to tell the user.
            dump: Name to save a frame under. Pass one only when the screen was not what was expected - an early exit that read the game correctly has
                nothing worth keeping.
            home: Whether to go back to the home screen. Pass False only from an exit that leaves the screen somewhere every flow behind it can start from,
                as both `GlobalWeeklyTask` flows do by entering through `open_commission_mode`. The park is remembered, so a run that ends on one still
                finishes at home.

        Returns:
            False, so a caller can `return self.stop_flow(...)` in one line.
        """
        self.flow_ended_early = True
        self.log_info(message, notify=True)
        if dump:
            self.dump_screen(dump)
        if home:
            self.go_home()
        else:
            self.parked = True
        return False

    def ensure_main(self, recheck_time=1, time_out=30, esc=True):
        """Back out until the home screen is showing.

        Args:
            recheck_time: Passed through to `is_main`.
            time_out: Seconds to keep trying before giving up.
            esc: Send Escape on unrecognised screens.

        Raises:
            Exception: The home screen was not reached within `time_out`.
        """
        self.parked = False
        if not self.wait_until(lambda: self.is_main(recheck_time=recheck_time, esc=esc), time_out=time_out):
            raise Exception('Could not reach the game home screen. Start the bot from the home screen.')

    def wait_pop_up(self, time_out=15, other=None, box=None, count=100, expected=False):
        """Dismiss reward and notice overlays until none are left.

        Args:
            time_out: Total seconds to keep dismissing.
            other: Extra match patterns to treat as dismissable.
            box: Region to search. Defaults to the bottom half.
            count: Maximum number of overlays to dismiss.
            expected: True when one is sure to come, so the first look waits for it with the whole of `time_out`.
        """
        if box is None:
            box = self.box.bottom
        check = list(POP_UPS)
        if other:
            check += other if isinstance(other, list) else [other]
        deadline = time.time() + time_out
        for look in range(count):
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            # Each look gets a short timeout of its own rather than the whole remaining budget. Spending
            # the entire budget establishing that no overlay is left is what made this appear to hang for
            # fifteen seconds after the last one was already gone. `time_out` still caps the total.
            budget = remaining if expected and look == 0 else min(POP_UP_CHECK_TIME_OUT, remaining)
            found = self.wait_ocr(match=check, box=box, settle_time=POP_UP_SETTLE, time_out=budget, raise_if_not_found=False)
            if not found:
                break
            # Overlays that say "click anywhere to exit" mean it. Clicking the instruction itself is the
            # dismissal the screen advertises, and more reliable than Escape, which some of them ignore.
            if clickable := [detected for detected in found if CLICK_ANYWHERE.search(detected.name)]:
                self.click(clickable[0], after_sleep=POP_UP_AFTER_CLICK)
            else:
                self.back(after_sleep=POP_UP_AFTER_CLICK)

    def _is_loading_frame(self, boxes):
        """Upstream's loading-screen hook, matched on the English label. An empty read is a loading or fading frame too.

        Args:
            boxes: One OCR read of the whole screen.

        Returns:
            True when the frame is a loading screen or carries no text at all.
        """
        return not boxes or bool(self.find_boxes(boxes, match=LOADING))

    def skip_dialogs(self, end_match, end_box=None, time_out=120, has_dialog=True, raise_if_not_found=True):
        """Click through story dialogue until one of `end_match` appears.

        Args:
            end_match: Patterns that mean the dialogue is over.
            end_box: Region to look for `end_match` in.
            time_out: Seconds to keep skipping.
            has_dialog: Tap the top-right skip affordance when nothing else matched.
            raise_if_not_found: Raise instead of returning when `time_out` is hit.

        Returns:
            The boxes that matched `end_match`, or None when it timed out and `raise_if_not_found` is False.

        Raises:
            Exception: Timed out while `raise_if_not_found` is True.
        """
        start = time.time()
        while time.time() - start < time_out:
            try:
                boxes = self.ocr()
            except AttributeError:
                self.log_info('capture returned an empty frame, retrying in 3s', notify=False)
                self.sleep(3)
                self.next_frame()
                continue
            if skip := self.find_boxes(boxes, match=SKIP):
                self.click(skip, after_sleep=2)
            elif no_alert := self.find_boxes(boxes, match=DO_NOT_REMIND):
                self.click(no_alert)
                self.sleep(0.2)
                self.click(self.find_boxes(boxes, match=CONFIRM), after_sleep=2)
            elif result := self.find_boxes(boxes, match=end_match, boundary=end_box):
                self.sleep(1)
                return result
            elif self.find_boxes(boxes, match=POP_UPS):
                self.back()
                self.sleep(1)
            else:
                if has_dialog and not self._is_loading_frame(boxes):
                    self.click_relative(0.95, 0.04)
                self.sleep(2)
            self.next_frame()
        if raise_if_not_found:
            raise Exception('Timed out skipping dialogue.')
        return None
