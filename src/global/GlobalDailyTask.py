import re
from typing import NamedTuple

import numpy as np
from ok import Box, find_boxes_by_name

from src.core.BaseGfTask import map_re, parse_time_option
from src.region import GLOBAL_CHECKS_GROUP, GLOBAL_CHECKS_ICON
from src.task_icons import ORANGE, two_tone

from .BaseGlobalTask import AUTO, BUTTON_PAUSE, CANCEL, CENTRE_DIALOG, CLAIM_ALL, CLICK_ANYWHERE, CONFIRM, CONFIRM_BUTTON, COUNTER, CREW_DECK, PAGE_DRAW_PAUSE, PROCEED, REWARDS_AT_START, SHOP, SKIP, TAB_BADGE_COLOUR
from .StageMap import ALREADY_CLEARED, EVENT_BATTLE_TIME_OUT, MAP_TITLE_BAND, STAGE_LIMIT, STAGE_PANEL, STAGE_PIECE, STAGE_STEP, StageMap

class BannerList(NamedTuple):
    """Where one client draws the home screen's event banners, as fractions of the frame."""

    # Where the first banner is clicked while the list is not scrolled.
    top: tuple
    # Height from one banner to the next.
    pitch: float
    # Where the top banner's title is read from.
    title_band: tuple


# Event. Banners stack down the top-left of the home screen, up to four at a time, and the event worth
# running is not always the top one. Only the first banner has a measured position - every event draws its
# own art, so there is nothing to match on, and the rest are stepped down from it by the pitch the list is
# drawn with. A pitch that is wrong lands the click in the gap between two banners, which opens nothing
# and is reported as there being no event there.
EVENT_SLOTS = 4
# The list can sit scrolled, so the banner positions are moved by however far the top banner's title is from where it is drawn unscrolled, which is
# `PC_BANNERS.top`'s height. Titles start at 0.037 to 0.046 across and the art's own lettering at 0.11, so the band stops between them. Lines of one
# title sit up to 0.006 apart against 0.024 to the next banner, and titles are 0.013 tall or more while the serial number above the list is 0.008.
BANNER_TITLE_GAP = 0.015
BANNER_TITLE_HEIGHT = 0.01
# Android draws the banners bigger. On a 1920x1080 MuMu capture their centres are 0.201, 0.294, 0.402 and 0.493, the top title is centred on 0.197
# and runs from 0.169 to 0.224, and the next banner's first line starts at 0.25. The serial number above the list is at 0.104 and 0.009 tall.
PC_BANNERS = BannerList((0.104, 0.157), 0.079, (0.0, 0.06, 0.07, 0.2))
ANDROID_BANNERS = BannerList((0.104, 0.197), 0.098, (0.0, 0.11, 0.09, 0.26))
EVENT_PAGE = re.compile(r'Challenge|Supply|Story', re.I)
# The older layout's button, the map's tab and the map's own title all read the bare word, in every click
# on record. Anchored because some events' part cards read "Story 0% Supply 0%".
SUPPLY = re.compile(r'^Supply$', re.I)

# Newer events have no Supply button of their own. They split into parts, one card each along the bottom
# of the event page carrying that part's own Story and Supply links, and a part that has not opened yet
# shows "Not enabled" above its title. Opening a card lands on its Story map with the Supply tab beside
# it, so `SUPPLY` is still what gets clicked - one screen later than on the older layout.
#
# The band starts below the mode entries up the sides of the page, which carry "Not enabled" of their own.
PART_BAND = (0.0, 0.72, 1.0, 1.0)
# A part card's link. Chiral Redundancy wrote "Supplies 0%" and Iliad writes "Supply 0%/100%".
SUPPLY_LINK = re.compile(r'Suppl(?:y|ies)', re.I)
NOT_ENABLED = re.compile(r'Not\s*enabled', re.I)
# A card with nothing cleared has no stage that offers Auto, so there is nothing on its map to run. A percentage OCR could not read at all
# does not match, and the card is kept rather than dropped.
SUPPLY_UNTOUCHED = re.compile(r'Suppl(?:y|ies)\s*0\s*%', re.I)
# A card with every stage cleared. A percentage OCR could not read at all does not match, and the card is looked into.
SUPPLY_DONE = re.compile(r'Suppl(?:y|ies)\s*100\s*%', re.I)
# A percentage OCR read as a box of its own, apart from the link it belongs to. The emulator read Iliad's "Supply 100%" as "Supply" and "100%".
PERCENT_PIECE = re.compile(r'^\d+\s*%$')
# How far from a link's right edge its stray percentage may start, as a fraction of frame width. The emulator's "100%" started 6 pixels
# inside the end of "Supply", and the next link on a card sits well over 100 pixels away.
PERCENT_GAP = 0.02
# Parts come in halves too, and Iliad's `Part 1.5` is a later part than `Part 1`.
PART_NUMBER = re.compile(r'Part\s*(\d+(?:\.\d+)?)', re.I)
# How far across one column of cards its text may spread, as a fraction of frame width. Chiral's two cards
# sit at opposite ends of the page, two thirds of the frame apart, so this takes in a whole card and never
# its neighbour. Iliad also stacks two cards up the right side, and those are told apart by height.
CARD_SPREAD = 0.25

# Event tickets, in the top-right corner of the event page. Every event puts the count in the same spot
# and none of them labels it, so it is found by position. The band stops above the event's own name,
# which sits just below it, and is generous to the left so a four-figure count still falls inside.
#
# This is a filter over a full-frame read, not a region to OCR. The count is a single glyph - measured
# at 8x25 - and the detector finds it in a whole frame but not in a crop around it, because a crop is
# resized before detection and one character does not survive that. `target_height` does not help: it
# scales relative to the frame, so asking for 260 shrank the crop to a quarter size and made it worse.
TICKETS_BAND = (0.86, 0.015, 1.0, 0.085)
TICKET_COUNT = re.compile(r'\d[\d,]*')

# How much to enlarge that corner before reading it. Six times turns an 8x25 glyph into 48x150, which is
# the size of ordinary on-screen text rather than something the detector has to be lucky to find.
TICKETS_ZOOM = 6

# How long to let the event page finish drawing before anything is read off it. Longer than the general
# because this page fades in over a second or more: an arrival check once matched its first word and the
# ticket corner was read 18ms later, while the event's own name was still materialising a letter at a time.
EVENT_PAGE_DRAW_PAUSE = 3
# Stage nodes sit in a horizontal band across the middle of the Supply map. Scanning a band rather than
# the whole frame keeps the repeated scroll-and-look cheap.
STAGE_BAND = (0.0, 0.38, 1.0, 0.62)
# How far the rightmost stage may move between two looks, as a fraction of frame width, and still count as the map having stopped. A broken label and
# a whole one share their left edge to within a pixel, and Iliad's stages sit 0.24 of the frame apart, so this sits well clear of both.
STAGE_SETTLED = 0.03
STAGE_SWIPES = 5
# A part has five Supply stages, so this reaches all of them with one look to spare for a label that read differently the second time.
SUPPLY_TRIES = 6
# An unlocked stage that has not been cleared draws `Auto` greyed out, and OCR reads it the same as a live one, so the button's background tells
# them apart. It is dark navy on a live button, which covers over half of it, and a flat (102, 102, 102) on a greyed one, which covers none.
AUTO_LIVE_COLOUR = {'r': (0, 60), 'g': (0, 70), 'b': (0, 80)}
AUTO_LIVE_MIN = 0.2

# Which banners hold the events worth running. Free text rather than a drop-down, because two events can
# overlap and either one, or both, can be the ones to run.
BANNER_SLOTS = 'Event Banner Slots'
BANNER_SLOTS_DEFAULT = '1'
BANNER_SLOTS_TEXT = (
    'Which of the home screen banners hold the events to run, counting from the top.\n'
    '"1" for the top banner, "2" when the event sits below another one, "1,2" or "2,3" when two events are running at once.\n'
    f'Up to {EVENT_SLOTS}, opened in the order given.'
)

# Named once because Claim Free Packs checks it to decide whether to leave the shop open for the Wishlist.
WISHLIST_FLOW = 'Buy Wishlist Items'

# The flows this task performs, in the order it performs them: (config key, method, settings text).
# Single source for the toggles, the settings descriptions, and the run order. `VerifyTasks` also reads
# it, so a flow added here becomes individually runnable without any further wiring.
FLOWS = (
    # First, because the food and drink buffs only apply to battles fought after they are picked up, and
    # every flow that fights comes later - Start Loop waits out the whole in-game Loop, and Run Event
    # Supply auto-battles as well. Running this last spent the day's buffs on nothing.
    ('Crew Deck', 'crew_deck',
     'Visits the Crew Deck stations - Tea Time at the coffee machine, Delicious Cuisine at the kitchen.\nWalks there on a timer, so the walk settings below may need adjusting.\nIt then claims the Recreation Point rewards.'),
    ('Claim Free Packs', 'shopping',
     'Claims the shop supply boxes that are currently free.'),
    # Straight after the free packs, which leave the shop open for it rather than going home in between.
    (WISHLIST_FLOW, 'buy_wishlist',
     'Buys everything waiting in the shop Wishlist, one in-game shop at a time.\nSpends in-game currency, never real money, and only on what is already on the Wishlist.'),
    ('Run Event Supply', 'run_event_supply',
     'First clears any uncleared Supply stages of each running event, then auto-battles the last one with the tickets left.\n'
     'Which home screen banners to open is set below.'),
    ('Claim Boundary Push Rewards', 'claim_boundary_push',
     'Collects the Breakthrough rewards under Commissions.'),
    # Last, because it is the only flow that parks the run - up to `LOOP_TIME_OUT` seconds watching a static
    # screen. Everything above it takes seconds and is done before the wait rather than behind it, so a run
    # stopped part way through, or one whose Loop ends somewhere unexpected, has already claimed the day.
    ('Start Loop', 'start_loop',
     'Opens the Dispatch Room and starts the in-game Loop automation, then waits for it to finish.'),
)

# The counts these flows show as rows on their single-flow tasks.
BOXES_CLAIMED = 'Boxes claimed'
SHOPS_BOUGHT = 'Shops bought from'
EVENTS_RUN = 'Events run'
STATIONS_VISITED = 'Stations visited'

# Flows that stay switched off until they are asked for. Buy Wishlist Items because it is the only flow
# that spends anything, and spending on the first run after an update is not something to decide on
# someone's behalf.
FLOWS_OFF_BY_DEFAULT = (WISHLIST_FLOW,)

# Shown behind the Instructions button on Global Daily. These are the requirements a first run most often trips over, taken from the README, with the full
# guide linked for everything else. The framework turns the bare URL into a link.
INSTRUCTIONS = (
    'Before the first run:\n'
    '1. Use a 16:9 game resolution, at least 1280x720.\n'
    '2. Turn off Windows Auto HDR.\n'
    '3. Use a dark home screen background. A white one breaks text recognition.\n'
    '4. Run this app as Administrator.\n'
    '\n'
    'Every step, what it spends, and how to tune the Crew Deck walks:\n'
    'https://github.com/steve1316/ok-gf2-english/blob/master/docs/en/global-tasks.md'
)

# In-game Loop automation. The client runs the dailies itself once this is started, which is why the
# Global task set is so much smaller than the CN one.
#
# The entry point is the fourth of the small unlabelled icons along the bottom-left of the home screen,
# so it has to be clicked by position. Everything after that is real text. Opening it lands on the
# Dispatch Room page, which is what we check to confirm the click landed.
LOOP_ICON = (0.213, 0.896)
# Android spaces the row wider, and the PC point lands on the chat icon. Measured off a 1920x1080 MuMu capture.
ANDROID_LOOP_ICON = (0.267, 0.870)
LOOP_SCREEN = re.compile(r'Dispatch Room|Start\s*Loop', re.I)
START_LOOP = re.compile(r'Start\s*Loop', re.I)
# OCR on an emulator can split the title into "Loop" and "ended". The lone "ended" has to be the whole line, so a longer one cannot match.
LOOP_ENDED = re.compile(r'Loop\s*ended|^\W*ended\W*$', re.I)
# The client asks before starting until its "Don't show this again" box has been ticked.
LOOP_PROMPT = re.compile(r'start the Loop', re.I)

# How long to wait for the in-game Loop to finish, and how often to look. The ceiling is generous because a batch that includes Gunsmoke Frontline
# regularly runs well past ten minutes before it reports back.
LOOP_TIME_OUT = 1200
LOOP_POLL_INTERVAL = 5

# Shop. The word the free box's dialog shows where a paid one shows its price.
FREE = re.compile(r'^Free$', re.I)
PURCHASE = re.compile(r'Purchase', re.I)

# Where the shop opens is not fixed: with a free pack waiting the game drops straight into Quality
# Selection, otherwise it opens on Premium Selections. Rather than depend on that, the category and each
# tab holding a free box are opened by name. "Quality Selection" wraps onto two lines that OCR splits
# apart, so it is matched on its first word alone - the same reason `CRYSTAL_COLLECTION` is.
QUALITY_SELECTION = re.compile(r'Quality', re.I)
# The two tabs carrying a free box, in the order they are visited: Treasured holds the Weekly Joy Supply
# Box, Regular the Daily Supply Box. Matched on the one distinctive word, since OCR splits the three-word
# tab labels unpredictably and neither word appears in another tab or in the category list. Regular is cut to
# its stem because a live read returned the tab as "Regul", which left the daily box unclaimed without a word.
FREE_BOX_TABS = (re.compile(r'Treasured', re.I), re.compile(r'Regul', re.I))
# The always-free box on each of those tabs, in the same order. The cards are clicked by name because an emulator draws them large enough that the
# Weekly box's "Free" sits below the screen while its name does not.
FREE_BOX_NAMES = (re.compile(r'Weekly ?Joy ?Supply', re.I), re.compile(r'Daily ?Supply ?Box', re.I))

# The card grid - everything right of the category sidebar and below the tab strip. Which card is the free
# one moves from tab to tab, so the whole grid is read rather than a measured corner. Reading only the
# bottom-right corner is what made this claim nothing at all on any page but Premium Selections.
CARD_GRID = (0.15, 0.18, 1.0, 1.0)

# Where the orange badge sits on a tab with something to claim, as (left, top, right, bottom) fractions of the frame from the start of the
# tab's first word and the top of its label. The first word is the anchor because its start stays put when OCR splits the label. Measured
# on Regular at 1920x1080, the badge spans x +207 to +226 and y -14 to +12. Treasured's tab is the same width with its label starting 15px
# further left, so its badge should land at +221 to +240. The region covers both and stops short of the next tab's badge.
TAB_BADGE_REGION = (0.099, -0.0185, 0.130, 0.0185)
# How much of the region has to be that orange. Over 217 kept frames, a badged Regular tab reads 0.112 to 0.126 and anything else on the shop reads 0.000.
# The idle deck reaches 0.005. The Items Obtained banner reaches 0.105, but the tabs are not being looked at then and a false reading only opens a tab.
TAB_BADGE_LIT_FRACTION = 0.05

# Wishlist, reached from the bottom-left of the shop. It gathers what has been picked out for later across
# six in-game shops, each its own category in a left rail. Every label there wraps onto two lines that OCR
# splits apart, so each is matched on its distinctive first word.
WISHLIST = re.compile(r'Wishlist', re.I)
WISHLIST_CATEGORIES = (
    re.compile(r'Furniture', re.I),
    re.compile(r'Platoon', re.I),
    re.compile(r'Dispatch', re.I),
    re.compile(r'Battlelog', re.I),
    re.compile(r'Neural', re.I),
    re.compile(r'Growth', re.I),
)

# A category holding something shows a count in a badge to the right of its name and level with it. Reading
# the rail once and opening only the categories that carry one costs a single look on a quiet day instead
# of six. A missed badge therefore means a purchase missed, never a purchase made by mistake - what
# is actually bought is decided by `PURCHASE_ALL` being on the category's own page.
BADGE = re.compile(r'^\d+$')
# How far apart a badge and its category's name may sit vertically, as a fraction of frame height. Generous
# because the name wraps onto two lines and OCR returns whichever line it pleases, while the badge sits
# level with the middle of both.
BADGE_ROW_TOLERANCE = 0.04
# The badge's yellow fill, about (240, 175, 22). Looked for as well as the number, because OCR skips a lone "1" and an emulator's rail cuts the last
# badge off at its bottom edge. Green starts at 140 to leave out the orange glow on the open category.
RAIL_BADGE_COLOUR = {'r': (220, 255), 'g': (140, 210), 'b': (0, 70)}
# Where the badge sits, from the left of the category's name to this fraction of frame width, and this fraction of frame height down from its top. An
# emulator's badge ends at 0.188 and its item list starts at 0.213. Its rows are 0.119 apart, so the height stays inside one row.
RAIL_BADGE_RIGHT = 0.2
RAIL_BADGE_HEIGHT = 0.06
# On the 2027-01-01 emulator rail a whole badge fills about 0.03 of that area, the cut-off one 0.004, and a row without one 0.
RAIL_BADGE_LIT_FRACTION = 0.002
# The swipe that brings the foot of an emulator's rail into view, as x then start and end y. The rail only overhangs by about half a row, so this runs
# well past its end and the same swipe reversed always lands back at the top.
RAIL_SWIPE = (0.104, 0.685, 0.278)

# The two buy buttons. "Purchase All" is only drawn on a category that has something in it, so its presence
# is the check for whether there is anything to buy here - a spent category shows Sold Out rows and no
# button at all. Both are matched in the bottom right, which takes in the buttons but not the dialog's
# "Confirm Purchase(s)" heading over on its left. Deliberately not the existing `PURCHASE`, which is a bare
# "Purchase" and would match that heading and the dialog's own title just as readily as either button.
PURCHASE_ALL = re.compile(r'Purchase All', re.I)
PURCHASE_CONFIRM = re.compile(r'Purchase\(?s\)?', re.I)
# The confirmation dialog's title, the proof that Purchase All opened anything. A category short of currency
# draws no dialog at all and leaves its rows on screen, so Back there leaves the Wishlist instead of a dialog.
PURCHASE_DETAILS = re.compile(r'Purchase ?Details', re.I)

# Any sign of a real-money price. The free box and the paid one are two tabs of a single popup and carry
# an identical Purchase button, and claiming the free box switches the popup to the paid tab, so the item
# that is open is not necessarily the one that was clicked. Nothing is ever bought without checking this first.
# A bare decimal has to be a whole number on its own. A blurred line at the foot of the free dialog read as
# "001002820.5589" on 2026-10-19, and matching "820.55" inside it refused that day's weekly box.
PRICE = re.compile(r'[$€£¥]|(?<![\d.])\d{1,4}\.\d{2}(?!\d)')

# The purchase dialog's own area. Scoped tightly on purpose: the shop page stays visible around the
# dialog, including the featured item's price and its own Purchase button, and reading those as if they
# belonged to the dialog is what made an earlier version refuse a genuinely free box as costing $9.99.
DIALOG_BAND = (0.14, 0.13, 0.86, 0.84)
# An emulator draws the same dialog larger. Its "Free" ends at x 0.89 and its buttons at y 0.875, both outside the band above.
ANDROID_DIALOG_BAND = (0.06, 0.06, 0.94, 0.90)

# Regular Commissions -> Boundary Push, which lists Breakthrough and Phase Clash as stacked cards. Only
# Breakthrough is wanted, and both cards carry an identical Proceed button, so the card is picked by
# title rather than by the button. The rewards then sit behind the Crystal Collection button in the
# bottom-right, matched on the first word alone because it wraps onto two lines that OCR splits apart.
BOUNDARY_PUSH = re.compile(r'Boundary Push', re.I)
# The Breakthrough card's reward row - "Reward Progress-Deep Layer" over three counters. Only the first
# says whether anything is left to collect. The Phase Clash card below says "Reward Details" instead, so
# this heading picks out the right card on its own.
REWARD_PROGRESS = re.compile(r'Reward Progress', re.I)

BREAKTHROUGH = re.compile(r'Breakthrough', re.I)
CRYSTAL_COLLECTION = re.compile(r'Crystal', re.I)
# The collection screen's own dispatch button, on screen only while at least one of the four slots is
# still empty. That makes its presence the check for whether there is anything to send out, which beats
# reading the plus symbol drawn in an empty slot - OCR has no word to give back for that.
DISPATCH = re.compile(r'Dispatch', re.I)

# How long to wait for the button itself once the card has been opened. Covers the card screen loading as
# well, which is why it is longer than a wait for something on a screen already up - the press that gets
# here does not sleep afterwards, so this budget is the whole allowance rather than a second helping.
CRYSTAL_BUTTON_TIME_OUT = 8

# Crew Deck. Unlike every other screen this is a walkable 3D area, so its two stations are reached by
# holding movement keys for a fixed time rather than by clicking anything. Entering always drops the
# character at the same spawn point, which is what makes fixed durations workable - each station re-enters
# the deck first so its walk always starts from there.
TEA_TIME = re.compile(r'Tea Time', re.I)
# The second alternative stands alone because OCR drops the leading word of a two-word prompt often enough.
DELICIOUS_CUISINE = re.compile(r'Delicious Cuisine|Cuisine', re.I)

# The flower answers with a list rather than a single prompt: Manage Flower, Make Into Hairflower, Set
# growth point, Formation, and the doll's own name. Hairflower harvests the flower, throwing away every
# day of growth, and it ends in the word the wanted entry is named for - so a bare `Flower` matches the
# one entry this must never click. Spelled out in full, with the bare leading word anchored so it covers
# OCR dropping the second word without reaching Hairflower.
MANAGE_FLOWER = re.compile(r'Manage\s*Flower|^Manage$', re.I)

# Anchored, because the same screen carries "Can be collected after 1 day(s) of watering" along its bottom.
WATER = re.compile(r'^Water$', re.I)

# The gift banner in the flower screen's bottom left. With nothing to claim it counts down the days of watering left instead.
PLANTING_CLAIMABLE = re.compile(r'Claimable\s*rewards', re.I)
PLANTING_REWARDS = re.compile(r'Planting\s*rewards', re.I)
# How far left of the banner's text the gift icon sits, as a fraction of frame width. Measured 53px on a 1920x1080 MuMu capture.
PLANTING_ICON_OFFSET = 0.028
ANDROID_PLANTING_CLOSE = (0.862, 0.105)

# The bottom right button is titled Invite Doll either way. Its second line reads Tend flower once unlocked, and how many Bloom Points it needs until then.
INVITE_DOLL = re.compile(r'Invite\s*Doll', re.I)
TEND_FLOWER = re.compile(r'Tend\s*fl\s*ower', re.I)
# How long the flower screen may take to come back from the watering animation and its reward popup.
FLOWER_SETTLE_TIME_OUT = 15


# Anchored, both of them. The cooking screen carries the words "Cannot Make Dishes" in its preview panel,
# which an unanchored Make would match.
MAKE = re.compile(r'^Make$', re.I)
NEXT = re.compile(r'^Next$', re.I)
# The Confirm Invite button, matched on its second word alone. `CONFIRM` would also match it, but naming
# the distinctive word keeps the two confirmations from being confused for one another.
INVITE = re.compile(r'Invite', re.I)

# The dish ends on an "Effects When Eaten" screen offering "To Battle!" beside Confirm. Nothing here ever
# clicks by position on that screen, because taking the wrong one of the two drops the bot into a battle
# it was never asked to fight. Named so a test can assert no pattern the flow clicks matches it.
TO_BATTLE = re.compile(r'To Battle', re.I)

# How many dishes are already in effect, from the line along the bottom of the dish screen: "Number of
# Experimental Dishes that can be effective at once 1/3". Anchored on the phrase rather than read as a
# bare counter, because the ingredient tiles on the same screen are covered in counters of their own.
ACTIVE_DISHES = re.compile(r'at once\s*(\d+)\s*/\s*\d+', re.I)

# The talk topics Tea Time's scene offers once the drink is served, each an "About ..." speech bubble around
# the doll. Anchored so a line of dialogue that merely contains the word is not taken for one, and read only
# above the name plate, since the dialogue line under it can start with the same word.
TOPIC = re.compile(r'^About\b', re.I)
TOPIC_BAND = (0, 0.1, 1, 0.78)

# A topic picked on an earlier visit carries a green check at the right end of its bubble. Bubbles are sized
# to their text, so the check sits anywhere from ~100px (About Leadership) to ~210px (About Pets) past the
# end of the words at 1920 wide - the reach covers the longer one with room to spare.
TOPIC_CHECK_REACH = 0.14

# What counts as the check. It measures about 53 more green than red or blue, peaking at 57, while every
# unpicked bubble in the kept frames peaks at 0 - the bubbles are white and the bar behind them brown or
# yellow, none of it green-dominant. A checked bubble reads ~0.056 green and an unchecked one exactly 0.0,
# so both bounds sit in open space.
TOPIC_GREEN_MARGIN = 30
TOPIC_PICKED_FRACTION = 0.01

# How long the first look waits for the topics before falling back to Skip. Skip is on screen the moment the
# scene starts, which can be before the bubbles have animated in, and a Skip pressed then jumps the choice.
# Looks after a Skip read once instead, since each press already sleeps while the screen settles.
TOPIC_TIME_OUT = 2

# Upper bounds on what follows an activity. The drink plays one scene, the dish two, one of which is
# dialogue whose Skip has to be pressed once per line, and skipping a scene can raise a confirmation of
# its own. None of that is a fixed shape, so these only stop the loops spinning on something that looks
# like a button but never goes away.
MAX_ACTIVITY_SCREENS = 4
MAX_SCENE_SKIPS = 10
MAX_SUMMARY_CONFIRMS = 3
SCENE_SKIP_TIME_OUT = 2
SUMMARY_CONFIRM_TIME_OUT = 3

# How long to give the first scene to come up after an activity is committed. Generous because it is only
# ever waited out when something has gone wrong - the normal path returns the moment Skip appears. Without
# it, the clearing loop reads the transition before the scene as the activity already being over.
ACTIVITY_START_TIME_OUT = 15

# Budgets for looks taken at a screen already known to be sitting still. A skip pass that found nothing
# has just spent its own budget watching that screen, and a scene that is genuinely playing offers Skip
# straight away, so waiting the full amount again only adds dead time to the end of every activity.
QUIET_CONFIRM_TIME_OUT = 1
SCENE_RECHECK_TIME_OUT = 0.5

# The first two ingredient tiles on the cooking grid, measured off a 1920x1080 capture. Any two will do -
# the dish is only worth the buff it gives - so this takes the first two rather than reading the grid.
INGREDIENT_SPOTS = ((0.236, 0.283), (0.308, 0.283))

# The Water button and the counter underneath it, measured off a 1920x1080 capture. Both are narrow on
# purpose: Fertilize sits immediately to the right as the same round button over the same shape of counter,
# so a band wide enough to reach it would answer with the fertilizer's count instead. They are split top
# from bottom for the same reason - the button's region holds the word Water and no number at all.
WATER_BUTTON_BAND = (0.74, 0.44, 0.87, 0.57)
WATER_COUNTER_BAND = (0.74, 0.57, 0.87, 0.65)
# The Android client draws the button and its counter lower and further left.
ANDROID_WATER_BUTTON_BAND = (0.71, 0.63, 0.81, 0.71)
ANDROID_WATER_COUNTER_BAND = (0.71, 0.73, 0.81, 0.79)

# How many times to look after pressing Water, and how long to wait between looks. The press already waits 2s, and one more look covers a
# counter still ticking over behind it. It only reads, and never presses Water a second time.
WATER_CONFIRM_READS = 2
WATER_CONFIRM_PAUSE = 2

# How many times to press Make before giving up on its confirmation. Upstream traced an ignored Make to Alt left held after the Alt-click into
# Tea Time, which GfInteraction now releases. The second press is a fallback, and a screen that ignores two is not going to answer a third.
MAKE_PRESSES = 2

# How many times to press Escape getting off the flower screen, and how long to give the deck to come back
# after each press. Watering plays no scene, but it does play an animation that swallows Escape for several
# seconds - a live run spent three presses inside one and closed nothing - so the presses are spaced by
# waiting for the deck rather than by a flat sleep. That returns the moment the animation ends and still
# covers a longer one. A watering that pays out needs one more: on 2026-11-06 the animation took the first
# press, Items Obtained the second and the flower screen the third, which left no press spare.
MAX_FLOWER_CLOSES = 4
FLOWER_CLOSE_TIME_OUT = 3

# (config key, default, settings text). Durations rather than coordinates, because the walk is the part
# that varies between setups and it is the only part a user can usefully tune.
WALK_OPTIONS = (
    ('Tea Time Walk', '0.636-1.25-0.495',
     'How long to hold each movement key walking from the Crew Deck entrance to the coffee machine, as left-forward-right in seconds.'),
    ('Delicious Cuisine Walk', '0.747',
     'How long to hold the back key walking from the Crew Deck entrance to the kitchen, in seconds.\nA tap right follows it.'),
    ('Water Flower Walk', '0.95-1.03-3.08',
     'How long to hold each movement key walking from the Crew Deck entrance to the flower pot, as right-back-right in seconds.'),
)

# Stations that have to be asked for, in the same shape as `WALK_OPTIONS`. Only the flower needs one: the
# pot lives in the Armory Passage by default and the walk is timed from the Hangar Passage, so this is off
# until someone has actually moved it. The other two stations are always worth visiting and take no toggle.
STATION_TOGGLES = (
    ('Water Flower', False,
     'Waters the flower pot for its daily growth, claims its planting rewards, and has a Doll tend it once that unlocks.\n'
     'Move the pot to the Hangar Passage first - the walk is timed from there, and the bot will walk into empty space if the pot is still in the Armory Passage.'),
)

# How long to give a screen to appear after the click that opens it. These waits re-read flat out, so a
# generous one spends its whole budget on a question the first redraw already answered.
SCREEN_SETTLE_TIME_OUT = 5

# How long to wait for the loaded deck, and for a station prompt once the walk has finished. `is_free_layer` used to count attempts of up to
# 10s each, and 3 of them gave the deck ~30s to load. It takes seconds now, so the same budget is spelled out rather than shrunk to 3s.
CREW_DECK_LOAD_TIME_OUT = 30
STATION_PROMPT_TIME_OUT = 4

# Fast travel, used to put the character back on the entrance spot after a walk misses its prompt. The walk
# back from one station drifts now and then, and fast travel to the Lounge lands where every walk is timed
# from without the two screen loads of leaving and coming in again. The button is text, the Lounge header
# is text, but the double chevron that travels there is not - it sits level with the header at the panel's
# right edge, measured off a 1920x1080 capture at x=1852.
FAST_TRAVEL = re.compile(r'Fast Travel', re.I)
# Anchored, because every entry under the header starts with the same word - "Lounge Display Wall".
LOUNGE = re.compile(r'^Lounge\W*$', re.I)
FAST_TRAVEL_PANEL = (0.69, 0.08, 1.0, 1.0)
LOUNGE_TRAVEL_X = 0.9646

# The movement key hints along the top of the walkable deck. Seeing them means an activity is well and
# truly over - the deck is only walkable again once its scenes and summaries have closed themselves - so
# they are what says an activity has finished, rather than repeatedly failing to find a Skip or a Confirm.
# Failing to find something costs a whole timeout each time it is asked, and asking four times over on a
# screen that had already gone back to the deck is what made the end of every activity take nine seconds.
#
# The same list and threshold upstream's `is_free_layer` uses, since it is the same evidence about the same screen.
DECK_KEY_HINTS = ['Esc', 'P', 'M', 'F1', 'F2', 'F3', 'F4']
DECK_KEYS_NEEDED = 5
# Android draws no key hints. The level pill at the top centre stays up for as long as the deck is walkable, unlike the room's name.
ANDROID_DECK_LEVEL = re.compile(r'Lv\.?\s*\d+', re.I)
ANDROID_DECK_LEVEL_BOX = (0.47, 0.02, 0.60, 0.10)

# What undoes each movement key. Stations are chained inside one visit, so the character walks back to the
# entrance between them rather than leaving and coming in again, and every walk is timed from that entrance.
OPPOSITE_KEYS = {'w': 's', 's': 'w', 'a': 'd', 'd': 'a'}

# The two buff icons in the bottom-left corner of the walkable deck, above the `B` hint, as
# left-top-right-bottom fractions of the frame. Each is a filled circle, blue while that activity's buff
# is up and neutral grey while it is not, so the fill says whether the trip to the station is worth
# taking. Fractions rather than pixels because they were measured off a 1920x1080 capture and have to
# hold at every other window size.
DRINK_BUFF_ICON = (0.0547, 0.8981, 0.0714, 0.9278)
FOOD_BUFF_ICON = (0.0750, 0.8981, 0.0932, 0.9278)
# The Android client draws the two icons larger and further right.
ANDROID_DRINK_BUFF_ICON = (0.0691, 0.9128, 0.0889, 0.9480)
ANDROID_FOOD_BUFF_ICON = (0.0971, 0.9128, 0.1169, 0.9480)

# The Recreation Points button along the top of the deck, and the X of the popup it opens, on an emulator. PC has `F2` for the one and Esc for the other.
RECREATION_KEY = 'f2'
ANDROID_RECREATION_ICON = (0.621, 0.058)
ANDROID_RECREATION_CLOSE = (0.924, 0.089)
RECREATION_PROGRESS = re.compile(r'Recreation\s*Point', re.I)

# What counts as lit. Across every Crew Deck frame kept so far a lit icon reads 0.55-0.68 blue and an
# unlit one reads 0.00, at every size down to 960x540, so anything in between separates them with room
# to spare. Blue is measured against red rather than against a fixed range, which is why the framework's
# own `calculate_color_percentage` is not used - the unlit grey sits inside any absolute blue range wide
# enough to hold every shade the lit one takes. The floor keeps a dark but blue-tinted pixel out.
# How blue a pixel has to be to count, and how much of the icon has to be that blue.
#
# The margin is the part that matters. The lit icon is a saturated blue that measures about 90 above red,
# while a merely blue-lit room measures about 22 - and the deck's spawn end is lit blue-grey, with the
# icon's container translucent over it. At a margin of 25 that room alone carried a grey icon to 0.365,
# past a 0.3 threshold, and the flow gave up that station for the day without anything having been used.
# At 50 every unlit icon measured so far reads exactly 0.0, in that room and out of it.
#
# The fraction comes down with it, since a stricter margin counts fewer pixels of a genuinely lit icon:
# real ones measure 0.19 to 0.33. Both bounds are set where the gap is widest rather than snug against
# either side, because the readings either side of it are 0.0 and 0.19, not neighbours.
BUFF_LIT_FRACTION = 0.1
BUFF_BLUE_MARGIN = 50
BUFF_BLUE_FLOOR = 70


class Station(NamedTuple):
    """One Crew Deck activity, how to walk to it, and what to do once it opens."""

    # Name shown in the log and used in screenshot filenames.
    label: str
    # Text that appears when the character is close enough to interact.
    prompt: re.Pattern
    # Movement keys held in order, walking from the deck entrance.
    keys: list
    # Config key holding this walk's hold durations.
    config_key: str
    # Seconds to pause between key presses, measured off a real walk.
    sleep_between: float
    # Name of the method that performs the activity once the station is open.
    action: str
    # Where this activity's buff icon sits in the bottom-left corner, as fractions of the frame. None for an
    # activity that grants no buff, which has nothing at the entrance to say whether it has been done.
    buff_icon: tuple
    # The same icon where the Android client draws it.
    android_buff_icon: tuple
    # Config key switching this station on, or None for one that always runs.
    toggle: str = None


# Visited in this order, each starting from the deck entrance.
STATIONS = (
    Station('Tea Time', TEA_TIME, ['a', 'w', 'd'], 'Tea Time Walk', 0.7, 'make_drink', DRINK_BUFF_ICON, ANDROID_DRINK_BUFF_ICON),
    # Holds `s`, then taps `d`, the same as the CN route. On 2026-11-20 the hold alone stopped just short:
    # only the doll's talk was on offer, and one tap right brought Delicious Cuisine into reach.
    Station('Delicious Cuisine', DELICIOUS_CUISINE, ['s', 'd'], 'Delicious Cuisine Walk', 1, 'cook_dish', FOOD_BUFF_ICON, ANDROID_FOOD_BUFF_ICON),
    # Last, and the only station that always costs its walk. Watering grants no buff, so nothing in the
    # corner says whether it has been done - the only counter that says so is on the flower's own screen,
    # behind the walk. Putting it after the two that can be ruled out from the entrance keeps that cost
    # last rather than in front of trips that may not be needed.
    Station('Water Flower', MANAGE_FLOWER, ['d', 's', 'd'], 'Water Flower Walk', 0.35, 'water_flower', None, None, 'Water Flower'),
)


def parse_tickets(names):
    """Pick the event ticket count out of what OCR found in the top-right corner.

    The band holds the ticket icon as well as the number, and the icon reads as junk, so this takes the first thing that is entirely a number rather than
    the first thing found.

    Args:
        names: The text OCR read in the ticket band.

    Returns:
        The count, or None when nothing there was a number.
    """
    for name in names:
        if TICKET_COUNT.fullmatch(name.strip()):
            return int(name.replace(',', ''))
    return None


def parse_active_dishes(text):
    """Read how many experimental dishes are already in effect, off the dish selection screen.

    A dish is only worth cooking while none is active - the buff does not stack, so cooking on top of one spends ingredients for nothing.

    Args:
        text: The bottom of the dish screen as OCR read it.

    Returns:
        How many dishes are in effect, or None when the line could not be found. None means unknown, not zero, so an unreadable line does not turn into a
        wasted dish.
    """
    if not (found := ACTIVE_DISHES.search(text)):
        return None
    return int(found.group(1))


def parse_uses_left(text):
    """Read a station's remaining daily uses out of its interaction prompt.

    The prompt reads "Tea Time 1/1", where the first number is how many times it has already been used today. Each activity is once a day, so walking into a
    spent one wastes a trip and clicks through screens that will not do anything.

    Args:
        text: The prompt line as OCR read it.

    Returns:
        How many uses are left, or None when the text carries no counter. None means unknown, not spent - a counter OCR failed to read is no reason to skip
        an activity that may well be available.
    """
    if not (counter := COUNTER.search(text)):
        return None
    used, total = int(counter.group(1)), int(counter.group(2))
    return max(0, total - used)


def blue_fraction(patch):
    """How much of a buff icon is the solid blue of a lit one.

    The lit icon is a solid blue circle and the unlit one is the same circle in neutral grey, so the reading is how much of the patch is blue rather than how
    blue any one pixel is. That survives the 3D deck behind it, which the circle is opaque over, and the white glyph drawn on top of it.

    Kept apart from the verdict so the number can be logged. A wrong reading and a marginal one look identical in a log that only records up or not up, and
    measured icons sit at either roughly 0.62 or exactly 0.0 - so anything between the two is evidence that the region is not on the icon at all.

    Args:
        patch: The icon region cut out of the frame, in the BGR order OpenCV captures in.

    Returns:
        The fraction of the patch that is blue, or 0.0 for a patch cropped clean off the edge of the frame.
    """
    if patch.size == 0:
        return 0.0
    blue, red = patch[:, :, 0].astype(int), patch[:, :, 2].astype(int)
    return float(((blue - red > BUFF_BLUE_MARGIN) & (blue > BUFF_BLUE_FLOOR)).mean())


def green_fraction(patch):
    """How much of a patch is the green of a picked topic's check.

    Args:
        patch: The region past the end of a topic's text, in the BGR order OpenCV captures in.

    Returns:
        The fraction of the patch that is green, or 0.0 for a patch cropped clean off the edge of the frame.
    """
    if patch.size == 0:
        return 0.0
    blue, green, red = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
    return float((green - np.maximum(blue, red) > TOPIC_GREEN_MARGIN).mean())


def buff_is_lit(patch):
    """Whether a buff icon is filled in rather than greyed out.

    Args:
        patch: The icon region cut out of the frame, in the BGR order OpenCV captures in.

    Returns:
        True when enough of the patch is blue to mean the buff is up.
    """
    return blue_fraction(patch) >= BUFF_LIT_FRACTION


def parse_banner_slots(option):
    """Turn the banner slots setting into the home screen banners to open, in order.

    Raises rather than falling back on the top banner, because a setting that reads as nothing sensible is a setting that has not been understood, and
    opening the wrong event spends its Expenditure before anything says so.

    Args:
        option: The setting value, for example "1" or "2,3".

    Returns:
        A list of slot numbers in the order they were written, with repeats dropped.

    Raises:
        ValueError: The setting is empty, names something that is not a whole number, or names a slot outside 1 to `EVENT_SLOTS`.
    """
    slots = []
    for piece in str(option).split(','):
        slot = int(piece.strip())
        if not 1 <= slot <= EVENT_SLOTS:
            raise ValueError(f'banner slot {slot} is outside 1 to {EVENT_SLOTS}')
        if slot not in slots:
            slots.append(slot)
    return slots


def banner_position(slot, banners):
    """Where a banner slot's click point sits, as a fraction of the frame.

    Args:
        slot: The slot number, counting from 1 at the top of the list.
        banners: The `BannerList` of the client in use.

    Returns:
        An (x, y) pair for `click_relative`.
    """
    x, y = banners.top
    return x, y + (slot - 1) * banners.pitch


def banner_shift(boxes, height, banners):
    """How far the banner list is scrolled from where `banner_position` expects it, read from the top banner's title.

    Args:
        boxes: OCR boxes from the banner title band of the home screen.
        height: Frame height in pixels.
        banners: The `BannerList` of the client in use.

    Returns:
        The offset to add to a banner's y, as a fraction of the frame. Negative when the list is scrolled up, 0 when no title is read.
    """
    lines = sorted((box for box in boxes if box.height >= BANNER_TITLE_HEIGHT * height), key=lambda box: box.y)
    if not lines:
        return 0
    top, bottom = lines[0].y, lines[0].y + lines[0].height
    for line in lines[1:]:
        if line.y - bottom > BANNER_TITLE_GAP * height:
            break
        bottom = max(bottom, line.y + line.height)
    return (top + bottom) / 2 / height - banners.top[1]


def part_titles(boxes):
    """Find the part card titles in a read of an event page.

    Args:
        boxes: What OCR read.

    Returns:
        A list of `(title Box, part number)` pairs in the order read.
    """
    return [(box, float(found.group(1))) for box in boxes if box.name and (found := PART_NUMBER.search(box.name))]


def names_a_part(boxes):
    """Whether any of a read's text is a part card's title, which is what an event page split into parts shows.

    Args:
        boxes: What OCR read.

    Returns:
        True when one of them names a part.
    """
    return bool(part_titles(boxes))


def with_percent(link, boxes, width):
    """Put back the percentage OCR read apart from a part card's link, so the checks on the link's text still see it.

    Args:
        link: A card's link Box, such as "Supply".
        boxes: What OCR read across the part cards.
        width: Frame width in pixels, for measuring how far apart two boxes are.

    Returns:
        A Box at the link's own place reading both, such as "Supply 100%". The link itself when it already has one or none sits beside it.
    """
    if link.name.rstrip().endswith('%'):
        return link
    end = link.x + link.width
    piece = min(
        (box for box in boxes if box.name and PERCENT_PIECE.match(box.name) and abs(box.y - link.y) < link.height and abs(box.x - end) < width * PERCENT_GAP),
        key=lambda box: abs(box.x - end), default=None)
    return link.copy(name=f'{link.name} {piece.name}') if piece else link


def open_part_links(boxes, width, pattern):
    """Find the mode links on every open part card of an event page that splits its modes into parts.

    A part that has not opened yet says "Not enabled" above its own title. Text belongs to the card whose title sits nearest it in the same column,
    since some events stack two cards up one side of the page.

    Args:
        boxes: What OCR read across the part cards.
        width: Frame width in pixels, for measuring how far apart two boxes are.
        pattern: Which links to take, such as `SUPPLY_LINK`.

    Returns:
        A list of `(part number, link Box)` pairs in the order read. The number is 0 when the card's title could not be read.
    """
    spread = width * CARD_SPREAD
    numbered = part_titles(boxes)

    def near(box, other):
        """Whether `box` and `other` sit in the same column of cards."""
        return abs(box.x - other.x) < spread

    def title_of(box):
        """The title of `box`'s own card: the one nearest it in its column, or None when that column has none that could be read."""
        return min((title for title, _ in numbered if near(title, box)), key=lambda title: abs(title.y - box.y), default=None)

    def part_of(link):
        """The part number on `link`'s own card, or 0 when it could not be read."""
        title = title_of(link)
        return next((number for box, number in numbered if box is title), 0)

    locked = find_boxes_by_name(boxes, NOT_ENABLED)
    return [
        (part_of(link), with_percent(link, boxes, width))
        for link in find_boxes_by_name(boxes, pattern)
        if not any(near(lock, link) and title_of(lock) is title_of(link) for lock in locked)
    ]


def pick_supplies_link(boxes, width):
    """Choose which part's Supply link to open, on an event page that splits its modes into parts.

    The later part is the one worth running, so the pick is the highest numbered part that can be run. A part that has not opened yet does not count,
    and nor does one with nothing cleared, which reads `Supply 0%`. A card whose number could not be read sorts below every numbered one and falls
    back on its position, which leaves a single-part event working without a case of its own.

    Args:
        boxes: What OCR read across the part cards.
        width: Frame width in pixels, for measuring how far apart two boxes are.

    Returns:
        The link Box to click, or None when nothing there was an open part with a Supply stage cleared.
    """
    links = [(number, link) for number, link in open_part_links(boxes, width, SUPPLY_LINK) if not SUPPLY_UNTOUCHED.search(link.name)]
    if not links:
        return None
    return max(links, key=lambda pair: (pair[0], pair[1].x))[1]


def uncleared_supply_links(boxes, width):
    """Find the open parts that still have Supply stages to clear.

    Args:
        boxes: What OCR read across the part cards.
        width: Frame width in pixels, for measuring how far apart two boxes are.

    Returns:
        `(part number, link Box)` pairs, oldest part first. A card whose percentage could not be read is kept.
    """
    links = open_part_links(boxes, width, SUPPLY_LINK)
    return sorted((pair for pair in links if not SUPPLY_DONE.search(pair[1].name)), key=lambda pair: pair[0])


def rightmost_stage(boxes):
    """The furthest-right stage label on an event's Supply map.

    A label read whole matches upstream's `map_re`. One that OCR broke apart counts from its first piece, which keeps the letters and the dash and
    still sits on the label, so clicking it opens the same stage.

    Args:
        boxes: What OCR read across the map's stage row.

    Returns:
        The rightmost stage `Box`, or None when nothing there looked like a stage label.
    """
    stages = find_boxes_by_name(boxes, [map_re, STAGE_PIECE])
    return max(stages, key=lambda box: box.x, default=None)


def walk_times(option, key_count):
    """Turn a walk-timing setting into one hold duration per movement key.

    A setting may name fewer durations than the walk has keys. Missing trailing values become 0, which `press_keys_sequence` sends as a tap rather than a
    hold, so a setting that is too short shortens the walk instead of raising.

    Args:
        option: The setting value, for example "0.636-1.25-0.495".
        key_count: How many movement keys the walk uses.

    Returns:
        A list of exactly `key_count` floats.

    Raises:
        ValueError: The setting is not a dash-separated list of numbers.
    """
    times = parse_time_option(option)
    return (times + [0.0] * key_count)[:key_count]


def reverse_walk(keys, times):
    """Turn a walk out from the deck entrance into the walk back to it.

    The way back is the way out played backwards, so the keys come in the opposite order with each swapped for the one that undoes it, and the durations
    reverse to match. Reversing a walk twice gives back the original, which is what makes chaining stations inside one visit safe.

    Args:
        keys: The movement keys the walk out holds, in order.
        times: One hold duration per key, in the same order.

    Returns:
        A `(keys, times)` pair describing the walk back.

    Raises:
        KeyError: A key has no opposite, which would strand the character part way through the deck.
    """
    return [OPPOSITE_KEYS[key] for key in reversed(keys)], list(reversed(times))


class GlobalDailyTask(StageMap):
    """Daily upkeep on the Global client.

    Global ships its own Loop automation, so this task mostly starts that and then picks up the handful of things Loop does not cover.
    """

    def __init__(self, *args, **kwargs):
        """Build the task and describe it for the sidebar.

        Args:
            *args: Passed to the framework task.
            **kwargs: Passed to the framework task.
        """
        super().__init__(*args, **kwargs)
        self.name = 'Global Daily'
        self.icon = two_tone('daily', ORANGE)
        self.group_name = GLOBAL_CHECKS_GROUP
        self.group_icon = GLOBAL_CHECKS_ICON
        self.description = 'Crew Deck, free packs, Event Supply and Boundary Push, then starts the in-game Loop.'
        self.instructions = INSTRUCTIONS
        self.support_schedule_task = True
        self.register_flows(FLOWS)
        self.default_config.update({key: default for key, default, _ in WALK_OPTIONS + STATION_TOGGLES})
        self.config_description.update({key: description for key, _, description in WALK_OPTIONS + STATION_TOGGLES})
        self.default_config[BANNER_SLOTS] = BANNER_SLOTS_DEFAULT
        self.config_description[BANNER_SLOTS] = BANNER_SLOTS_TEXT
        # Group each setting under the flow that reads it. On the Global tasks that is what keeps a single-flow
        # task down to its own flow's settings. It does not hide anything on the daily itself - that would
        # need the framework's `config_type` sub-configs, which no Global task sets up.
        groups = {
            'Crew Deck': [key for key, _, _ in WALK_OPTIONS + STATION_TOGGLES],
            'Run Event Supply': [BANNER_SLOTS],
        }
        self.default_config_group.update(groups)
        # Setting -> the switches it is locked without, for `src.row_locks`: its flow's, and its station's own when it has one.
        toggles = {station.config_key: station.toggle for station in STATIONS if station.toggle}
        self.config_needs = {key: (flow, toggles[key]) if key in toggles else (flow,) for flow, keys in groups.items() for key in keys}
        self.default_config.update({key: False for key in FLOWS_OFF_BY_DEFAULT})

    def run(self):
        """Run every enabled daily flow, in the order `FLOWS` lists them."""
        self.run_flows(FLOWS, 'Global Daily')

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Loop automation

    def start_loop(self):
        """Open the Dispatch Room, start the in-game Loop, and wait for it to report back.

        The Loop runs for minutes at a time against a static screen, so the wait is a throttled poll rather than a tight one. Anything the Loop covers is
        deliberately not automated here.

        Must start from the home screen. The Loop icon is unlabelled and clicked by position, so on any other screen that press lands on whatever happens to
        be there. Nothing ahead of this flow may park - see the `home` argument of `stop_flow`.
        """
        self.info_set('current_task', 'start_loop')
        # No sleep: the wait below is for the screen this click opens, so it already covers the loading.
        self.click_relative(*self.pick(LOOP_ICON, ANDROID_LOOP_ICON))
        if not self.wait_ocr(match=LOOP_SCREEN, box=self.box.left, time_out=SCREEN_SETTLE_TIME_OUT, log=True):
            return self.stop_flow('Clicking the Loop icon did not open the Dispatch Room, skipping.')
        if not self.wait_click_ocr(match=START_LOOP, box=self.box.bottom_left, time_out=SCREEN_SETTLE_TIME_OUT, after_sleep=2):
            return self.stop_flow('Could not find the Start Loop button, skipping.')
        dialog = self.box_of_screen(*CENTRE_DIALOG)
        if self.wait_ocr(match=LOOP_PROMPT, box=dialog, time_out=2) and not self.wait_click_ocr(match=CONFIRM_BUTTON, box=dialog, time_out=5, after_sleep=2):
            return self.stop_flow('Could not confirm starting the Loop, skipping.', dump='loop_prompt')
        self.log_info('Loop started, waiting for it to finish.', notify=True)
        if self.poll_ocr(LOOP_ENDED, box=self.box.top, time_out=LOOP_TIME_OUT, interval=LOOP_POLL_INTERVAL):
            self.log_info('Loop finished.', notify=True)
            # The summary lists everything the Loop collected, behind a single Confirm at the bottom.
            self.wait_click_ocr(match=CONFIRM, box=self.box.bottom, time_out=10, after_sleep=2)
        else:
            self.log_info(f'Loop did not report finishing within {LOOP_TIME_OUT}s.', notify=True)
        self.go_home()

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Shop

    def shopping(self):
        """Open the shop and claim every supply box that is currently free.

        The category and both tabs are opened by name rather than the shop being read wherever it happened to land. The landing page moves - a waiting free
        pack redirects into Quality Selection - and the free box sits somewhere different on each, so reading only the page the shop opened on missed both
        the weekly box and the daily one. A tab with no badge has nothing to claim, so it is not opened at all.

        Stays in the shop when Buy Wishlist Items runs next, since that flow starts in the shop too and going home first only meant walking straight back.
        """
        self.info_set('current_task', 'shopping')
        # No sleep: the category click below waits for the shop's own rail to appear.
        self.click_ocr_word(SHOP, box=self.box.right, pause=0, raise_if_not_found=True)  # pause=0: the home screen is already still.
        claimed = 0
        # Arrival is the tab strip the category opens with, whose two names appear in no other tab and in
        # no category, so it says the category is open rather than merely pressed.
        if self.press_until(lambda: self.click_ocr_word(QUALITY_SELECTION, box=self.box.left, time_out=SCREEN_SETTLE_TIME_OUT),
                            list(FREE_BOX_TABS), box=self.box.top, what='Quality Selection'):
            for tab, name in zip(FREE_BOX_TABS, FREE_BOX_NAMES):
                found = self.wait_ocr(match=tab, box=self.box.top, time_out=5)
                if not found:
                    self.log_info(f'Could not find the {tab.pattern} tab, so its free box was not checked.')
                    self.dump_screen(f'shop_no_{tab.pattern}_tab')
                elif self.tab_has_badge(found[0], tab):
                    self.sleep(BUTTON_PAUSE)
                    self.click_box_by_match_position(found, tab, after_sleep=2)
                    claimed += self.claim_free_box(name)
        else:
            # Without the category this is on a page it does not recognise, and the page is still worth
            # reading before giving up - it is where the daily box used to be claimed from.
            self.log_info('Could not open the Quality Selection category, claiming from the page the shop is on instead.')
            claimed += sum(self.claim_free_box(name) for name in FREE_BOX_NAMES)
        self.tally(BOXES_CLAIMED, claimed)
        self.log_info(f'claimed {claimed} free supply box(es)', notify=True)
        if self.config.get(WISHLIST_FLOW):
            # Parked rather than left as is, so a run that ends here still finishes at home.
            self.parked = True
        else:
            self.go_home()

    def tab_has_badge(self, label, tab):
        """Whether a shop tab carries the orange badge that says something on it can be claimed.

        Args:
            label: The box OCR read the tab's label into, which may hold only part of the label or a neighbouring tab's too.
            tab: The pattern that found the label, used to locate the tab's first word inside it.

        Returns:
            True when the badge is there or it cannot be told, since a skipped tab loses its free box. False when the tab has no badge. An emulator
            cannot be told: its tabs are wider, and where the badge lands on them has not been measured.
        """
        frame = self.frame
        if frame is None or self.is_adb():
            return True
        word_x = label.x + label.width * tab.search(label.name).start() / len(label.name)
        left, top, right, bottom = TAB_BADGE_REGION
        region = Box(x=int(word_x + left * self.width), y=int(label.y + top * self.height), to_x=int(word_x + right * self.width), to_y=int(label.y + bottom * self.height))
        fraction = self.calculate_color_percentage(TAB_BADGE_COLOUR, region)
        # The number goes in the log beside the verdict, since a wrongly skipped tab loses a free box and nothing else would say why.
        if fraction < TAB_BADGE_LIT_FRACTION:
            self.log_info(f'the {tab.pattern} tab has no badge ({fraction:.3f}), so not opening it')
            return False
        return True

    def claim_free_box(self, name):
        """Claim one of the always-free supply boxes, found by its name.

        Args:
            name: Pattern for the box's name on its card, one of `FREE_BOX_NAMES`.

        Returns:
            True when the box was claimed, False when its card was not found or the purchase did not go through.
        """
        card = self.wait_ocr(match=name, box=self.box_of_screen(*CARD_GRID), time_out=3)
        if not card:
            return False
        self.click(card[0], after_sleep=1.5)
        # Read the dialog before committing. The card's name is not proof that a free item is what
        # ended up open, so this asks the dialog itself: it has to say Free, and it has to show no price.
        # Both, so that neither a missing label nor an unreadable price is enough to authorise a spend.
        opened = self.ocr(box=self.box_of_screen(*self.pick(DIALOG_BAND, ANDROID_DIALOG_BAND)), log=True)
        if priced := self.find_boxes(opened, match=PRICE):
            self.log_info(f'the open item costs {priced[0].name}, backing out without buying', notify=True)
            self.back(after_sleep=1)
            return False
        if not self.find_boxes(opened, match=FREE):
            self.log_info('the open item is not marked Free, backing out without buying', notify=True)
            self.back(after_sleep=1)
            return False
        purchase = self.find_boxes(opened, match=PURCHASE)
        if not purchase:
            self.log_info('opened a free supply box but found no Purchase button, backing out.')
            self.back(after_sleep=1)
            return False
        self.click(purchase[0], after_sleep=1.5)
        self.wait_pop_up(time_out=5, count=2)
        self.close_pack_dialog()
        return True

    def close_pack_dialog(self):
        """Close the supply box popup, which is left showing a priced pack once the free one has been claimed.

        The free box and the paid one are two tabs of the same popup, and claiming the free box switches the popup over to the paid tab by itself. A
        priced dialog here is the normal end of a successful claim, not a misclick, but leaving it open blocks the way out of the shop.

        A price and a Cancel button both have to be present before anything is clicked. The shop page itself carries prices, so a price alone is not a
        dialog, and acting on one would mean pressing things on an ordinary page.

        Returns:
            True when a dialog was closed.
        """
        dialog = self.ocr(box=self.box_of_screen(*self.pick(DIALOG_BAND, ANDROID_DIALOG_BAND)), log=True)
        priced = self.find_boxes(dialog, match=PRICE)
        cancel = self.find_boxes(dialog, match=CANCEL)
        if not (priced and cancel):
            return False
        # Matched by name, never by position: Purchase sits directly beside Cancel in this dialog.
        self.log_info(f'closing the supply box popup, left showing the paid tab ({priced[0].name})')
        self.click(cancel[0], after_sleep=1.5)
        return True

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Wishlist

    def buy_wishlist(self):
        """Buy everything waiting in the shop Wishlist, one in-game shop at a time.

        The only flow that spends anything, so it is off until it is switched on, and it is built to fail towards buying nothing: it opens only categories
        whose rail badge says they hold something, presses Purchase All only where the game draws one, and reads the confirmation dialog for a real-money
        price before pressing anything in it.

        Select All is never touched. It comes up already ticked, so clicking it would clear the selection and buy nothing.
        """
        self.info_set('current_task', 'buy_wishlist')
        if not self.open_wishlist():
            return self.stop_flow('No Wishlist in the shop, skipping.', dump='wishlist_missing')
        flagged = self.flagged_categories()
        if not flagged:
            return self.stop_flow('Nothing waiting on the Wishlist.')
        bought = 0
        for category in flagged:
            if not self.click_ocr_word(category, box=self.box.left, time_out=5, after_sleep=2):
                self.log_info(f'could not open the {category.pattern} category, skipping it')
                continue
            if self.purchase_category(category.pattern):
                bought += 1
        self.tally(SHOPS_BOUGHT, f'{bought} of {len(flagged)}')
        self.log_info(f'bought from {bought} of {len(flagged)} Wishlist category(ies)', notify=True)
        self.go_home()

    def open_wishlist(self):
        """Open the Wishlist, from the shop Claim Free Packs left open when it did, or from the home screen otherwise.

        The parked shop is probed with a single read. When the button is not there, most likely behind a leftover popup, this goes home and takes the usual
        route, so it is never worse than starting from home. Without a park the home screen is up and there is nothing to probe.

        Returns:
            The Wishlist button that was clicked, or a falsy value when it could not be found.
        """
        if self.parked:
            if showing := self.ocr(match=WISHLIST, box=self.box.bottom_left):
                self.log_info('already in the shop, opening the Wishlist from here')
                self.click(showing[0], after_sleep=2)
                return showing[0]
            self.go_home()
        # No sleep: the Wishlist click below waits for the shop to be up.
        self.click_ocr_word(SHOP, box=self.box.right, pause=0, raise_if_not_found=True)  # pause=0: the home screen is already still.
        return self.click_ocr_word(WISHLIST, box=self.box.bottom_left, time_out=5, after_sleep=2)

    def flagged_categories(self):
        """Which Wishlist categories carry a count badge.

        Read off one look at the rail rather than by opening each category in turn. The badge sits to the right of its category's name and level with it, so
        it is paired by position the same way `read_counter_under` pairs a counter with its heading. The number or the badge's yellow is enough.

        An emulator's rail is too tall for the screen, so there it is read again scrolled to its foot. It is scrolled back afterwards, because the foot
        hides the first category's name and the caller presses categories by name.

        Returns:
            The patterns of the categories holding something, in rail order.
        """
        flagged = self.flagged_on_screen()
        if self.is_adb():
            x, low, high = RAIL_SWIPE
            self.swipe_relative(x, low, x, high, duration=0.5)
            self.sleep(PAGE_DRAW_PAUSE)
            below = self.flagged_on_screen()
            self.swipe_relative(x, high, x, low, duration=0.5)
            self.sleep(PAGE_DRAW_PAUSE)
            flagged = [category for category in WISHLIST_CATEGORIES if category in flagged or category in below]
        self.log_info(f'Wishlist categories holding something: {[category.pattern for category in flagged] or "none"}')
        return flagged

    def flagged_on_screen(self):
        """Which Wishlist categories carry a count badge in the part of the rail on screen now.

        Returns:
            The patterns of the categories holding something, in rail order.
        """
        rail = self.ocr(box=self.box.left, log=True)
        badges = [box for box in rail if BADGE.match(box.name.strip())]
        tolerance = self.height * BADGE_ROW_TOLERANCE
        flagged = []
        for category in WISHLIST_CATEGORIES:
            found = self.find_boxes(rail, match=category)
            if not found:
                continue
            name = found[0]
            middle = name.y + name.height / 2
            numbered = any(badge.x > name.x and abs(badge.y + badge.height / 2 - middle) <= tolerance for badge in badges)
            if numbered or self.rail_badge_lit(name):
                flagged.append(category)
        return flagged

    def rail_badge_lit(self, name):
        """Whether the yellow of a count badge shows on a Wishlist category's row.

        Args:
            name: The box OCR read the category's name into.

        Returns:
            True when enough of the row is badge yellow.
        """
        region = Box(x=name.x, y=name.y, to_x=int(self.width * RAIL_BADGE_RIGHT), to_y=int(name.y + self.height * RAIL_BADGE_HEIGHT))
        return self.calculate_color_percentage(RAIL_BADGE_COLOUR, region) >= RAIL_BADGE_LIT_FRACTION

    def purchase_category(self, label):
        """Buy everything selected in the category that is open.

        Args:
            label: The category's name, for the log.

        Returns:
            True when a purchase went through.
        """
        # A category with nothing left shows Sold Out rows and no button at all, so this is the check for
        # whether there is anything here rather than a step that is expected to succeed.
        if not self.wait_click_ocr(match=PURCHASE_ALL, box=self.box.bottom_right, time_out=3, after_sleep=2):
            return False
        dialog = self.ocr(box=self.box_of_screen(*DIALOG_BAND), log=True)
        if not self.find_boxes(dialog, match=PURCHASE_DETAILS):
            self.log_info(f'{label}: Purchase All opened no dialog, most likely not enough currency. Skipping it.', notify=True)
            return False
        # Everything on the Wishlist trades in an in-game currency, so a real-money price here means this is
        # not the dialog it looks like. Checked before anything in it is pressed, the same way a free supply
        # box is checked before its Purchase.
        if priced := self.find_boxes(dialog, match=PRICE):
            self.log_info(f'{label}: the confirmation shows a real-money price ({priced[0].name}), backing out without buying', notify=True)
            self.back(after_sleep=1)
            return False
        if not self.wait_click_ocr(match=PURCHASE_CONFIRM, box=self.box.bottom_right, time_out=5, after_sleep=2):
            self.log_info(f'{label}: no confirm button on the Purchase Details dialog, backing out.', notify=True)
            self.back(after_sleep=1)
            return False
        self.log_info(f'{label}: bought what was on the Wishlist')
        # The reward popup came 3 to 8 seconds after this on 2027-01-01, and one left up hides the rail from the next category.
        self.wait_pop_up(time_out=15, count=2, expected=True)
        return True

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Event Supply

    def configured_slots(self, skipping):
        """Read the banner slots to run off the setting, telling the user when it cannot be read.

        Args:
            skipping: What gets left out when it cannot, for the message.

        Returns:
            The slot numbers, or None when the setting is not a list of positions.
        """
        try:
            return parse_banner_slots(self.config.get(BANNER_SLOTS))
        except ValueError:
            self.log_info(f'The {BANNER_SLOTS} setting is not a list of banner positions from 1 to {EVENT_SLOTS}, skipping {skipping}.', notify=True)
            return None

    def run_event_supply(self):
        """First-clear the Supply stages of each configured event, then auto-battle the last cleared one."""
        self.info_set('current_task', 'run_event_supply')
        if (slots := self.configured_slots('Event Supply')) is None:
            return
        ran = 0
        for slot in slots:
            self.log_info(f'opening the event banner in slot {slot}')
            # `stop_flow` returns False, and a slot that ran through returns nothing.
            ran += self.event_supply_slot(slot) is not False
            self.tally(EVENTS_RUN, f'{ran} of {len(slots)}')

    def event_supply_slot(self, slot):
        """Run one banner's event, from the home screen back to it.

        Every event has the same shape behind a differently-named banner, so nothing here matches the event's own title. Both endings go through `go_home`,
        so the next slot starts where this one did.

        Args:
            slot: Which banner to open, counting from 1 at the top.
        """
        # None of the clicks through this flow sleep afterwards. Each is followed by a wait for whatever it
        # is meant to bring up, and those waits return the moment it appears - a fixed sleep in front of one
        # is time spent whether or not the game needed it. The two clicks that do still sleep are the ones
        # whose effect no wait covers: the stage list is read outright, and Max only changes a number on a
        # dialog that is already up.
        if not self.open_event(slot):
            return False
        # Checked here, before anything is navigated to or spent. Without tickets the stage cannot be run
        # at all, so the whole trip through the map and the auto dialog would be for nothing.
        if self.no_event_tickets():
            return self.stop_flow('No event tickets left, so there is nothing to run.')
        if not self.first_clear_supply(slot):
            return False
        if self.no_event_tickets():
            self.log_info('Every event ticket went on first clears.')
            return self.go_home()
        if not self.open_supply_map():
            if self.ocr(match=SUPPLY_UNTOUCHED, box=self.box.bottom):
                return self.stop_flow('Nothing is cleared in any open Supply part yet, so there is nothing to auto-battle.')
            return self.stop_flow('This event has no Supply mode, skipping.', dump='no_supply_mode')
        stage = self.open_repeatable_supply_stage()
        if not stage:
            return self.stop_flow('Found no Supply stage that offers Auto, skipping.', dump='event_supply_no_stages')
        self.log_info(f'running event supply stage {stage.name}')
        if not self.run_auto_battles(EVENT_BATTLE_TIME_OUT):
            return self.stop_flow('Could not run the Supply auto battles, skipping.', dump='event_supply_auto_battles')
        self.go_home()

    def first_clear_supply(self, slot):
        """First-clear the uncleared Supply stages of each open part, oldest part first, at one event ticket each.

        Every Supply stage pays the same, so a first clear is worth as much as a repeat of the last one and opens the next.

        Args:
            slot: The banner slot, with its event page up.

        Returns:
            True with the event page up again, False when it could not be got back.
        """
        visited = set()
        while tickets := self.event_tickets():
            if cards := self.read_part_band():
                part = next((pair for pair in uncleared_supply_links(cards, self.width) if pair[0] not in visited), None)
                if not part:
                    break
                number, link = part
                visited.add(number)
                self.click(link)
                opened = self.press_supply_tab()
            elif not (opened := self.open_supply_map()):
                # The older layout has no part cards and one Supply map. Not reaching it is reported by the auto battles' own try.
                break
            if opened and self.clear_supply(tickets):
                self.go_home()
            else:
                self.stop_flow('Could not first clear the Supply stages of a part.', dump='event_supply_first_clear')
            if not self.open_event(slot):
                return False
            if not cards:
                break
        if tickets is None:
            self.log_info('Could not read the ticket count, so no Supply stage is first cleared.')
        return True

    def clear_supply(self, tickets):
        """Play each uncleared stage of the Supply map that is up, while the tickets last.

        The stage is not taken from under the chevron, since the Supply map stops scrolling before its last stages get there.

        A cleared stage whose check mark was not recognised is closed and passed over, since events draw the mark differently. It costs no ticket.

        Args:
            tickets: How many event tickets are left.

        Returns:
            True when nothing is left that can be played, False when something was not understood.
        """
        seen, cleared, played = set(), set(), 0
        for _ in range(STAGE_LIMIT):
            if played >= tickets:
                break
            # Looked at twice, since one read can lose a label.
            stage = self.next_supply_stage(cleared) or self.next_supply_stage(cleared)
            if not stage:
                break
            self.log_info(f'first clearing Supply stage {stage.name}')
            result = self.play_unplayed(stage, seen)
            if not result:
                return False
            if result is ALREADY_CLEARED:
                cleared.add(stage.name)
                self.back()
            else:
                played += 1
        return True

    def next_supply_stage(self, cleared):
        """Let the Supply map draw, then find the next stage on it to first-clear.

        Args:
            cleared: Names of the labels found to be cleared despite showing no known check mark, to pass over.

        Returns:
            The stage's label Box, or None when none is showing.
        """
        self.sleep(PAGE_DRAW_PAUSE)
        return self.open_stage_in_view([label for label in self.stage_labels() if label.name not in cleared])

    def read_part_band(self):
        """Read the part cards along the bottom of an event page.

        Returns:
            What OCR read across them, or an empty list when no card's title is there.
        """
        boxes = self.find_boxes(self.ocr(box=self.box.bottom), boundary=self.box_of_screen(*PART_BAND))
        return boxes if names_a_part(boxes) else []

    def open_event(self, slot):
        """Click a banner slot on the home screen and wait for its event page.

        Args:
            slot: Which banner to open, counting from 1 at the top.

        Returns:
            True once the event page is up. False when the slot opened nothing, which has then been reported and the flow stopped.
        """
        banners = self.pick(PC_BANNERS, ANDROID_BANNERS)
        x, y = banner_position(slot, banners)
        boxes = self.ocr(box=self.box_of_screen(*banners.title_band), log=True)
        self.click_relative(x, y + banner_shift(boxes, self.height, banners))
        if self.wait_page(EVENT_PAGE, box=self.box.bottom_right, time_out=SCREEN_SETTLE_TIME_OUT, pause=EVENT_PAGE_DRAW_PAUSE, log=True):
            return True
        return self.stop_flow(f'No event banner in slot {slot} on the home screen, skipping.', dump=f'no_event_banner_slot_{slot}')

    def no_event_tickets(self):
        """Whether the event has no tickets left, confirmed rather than believed on one look.

        0 is the only count that stops the run, and it is also what a counter still drawing itself reads as, so it is looked at twice before it is acted on.
        The costs are not symmetric: going ahead on a stale count wastes a trip through the map, while stopping on a false one skips the event and reports it
        as a normal empty day.

        Returns:
            True when the corner read 0 both times.
        """
        if self.event_tickets() != 0:
            return False
        self.log_info('the ticket count read 0, looking again in case the corner was still drawing')
        self.sleep(PAGE_DRAW_PAUSE)
        return self.event_tickets() == 0

    def event_tickets(self):
        """How many event tickets are left, read off the top-right corner of the event page.

        Returns:
            The count, or None when it could not be read - in which case the caller should go ahead, since an unreadable count is not evidence of an empty
            one.
        """
        band = self.box_of_screen(*TICKETS_BAND)
        names = self.read_enlarged(band, TICKETS_ZOOM)
        tickets = parse_tickets(names)
        if tickets is None:
            # Second chance by a different route. A whole frame finds this glyph about half the time, which
            # is no use alone but is worth having behind a method that does not depend on the same luck.
            names += [box.name for box in self.find_boxes(self.ocr(log=True), boundary=band)]
            tickets = parse_tickets(names)
        if tickets is None:
            self.log_info(f'could not read the event ticket count from {names}, so going ahead')
            # Saved so the corner can be looked at directly. Guessing at coordinates for something that
            # reads as nothing at all is how the first attempt at this band went.
            self.dump_screen('event_tickets_unreadable')
        else:
            self.log_info(f'{tickets} event ticket(s) left')
        return tickets

    def open_supply_map(self):
        """Get from an event's landing page to its Supply map.

        Two layouts. Older events put a Supply button straight on the landing page. Newer ones split the event into parts, each a card along the bottom with
        a Supply link of its own, and opening one lands on that part's Story map with the Supply tab beside it. Either way what is pressed next is a
        `Supply` in the bottom right, so only reaching it differs.

        Returns:
            True once the Supply map is up, False when neither layout was recognised.
        """
        found = self.wait_until(self.supply_entry, time_out=SCREEN_SETTLE_TIME_OUT)
        if not found:
            return False
        # Asked of `supply_entry` rather than read off the box. OCR can split a card's link from its percentage, and the bare "Supply" left over looks
        # just like the older layout's button.
        entry, on_card = found
        if on_card:
            self.log_info(f'this event splits into parts, opening {entry.name!r}')
            # No sleep: the press below waits for the tab strip this brings up.
            self.click(entry)
        return self.press_supply_tab()

    def press_supply_tab(self):
        """Switch an event's map to its Supply tab.

        Returns:
            True once the Supply map is up, False when the tab was not found or did not take.
        """
        return self.press_until(
            lambda: self.wait_click_ocr(match=SUPPLY, box=self.box.bottom_right, time_out=SCREEN_SETTLE_TIME_OUT),
            SUPPLY, box=self.box_of_screen(*MAP_TITLE_BAND), what='Supply')

    def supply_entry(self):
        """Find the way onwards on whichever layout this event's landing page uses.

        One OCR pass answers for both. Asking for the direct button first with a wait of its own spent a whole timeout on every part-style event before
        looking at the cards that had been on screen the entire time. Not logged: this is polled flat out, and a read of half the frame per pass fills the
        log with the same screen twenty times over. The frame is saved once by the caller when none of the passes found anything.

        Returns:
            `(Box to click, whether it is a part card's link)`, or None when neither layout was recognised.
        """
        boxes = self.ocr(box=self.box.bottom)
        cards = self.find_boxes(boxes, boundary=self.box_of_screen(*PART_BAND))
        # A page of part cards has no button of its own, so a bare "Supply" that OCR broke off one of them is
        # left to the card picker. Otherwise this is the same pattern and corner the older layout always used.
        if not names_a_part(cards) and (direct := self.find_boxes(boxes, match=SUPPLY, boundary=self.box.bottom_right)):
            return direct[0], False
        link = pick_supplies_link(cards, self.width)
        return (link, True) if link else None

    def auto_is_live(self, button):
        """Whether a stage panel's `Auto` can be pressed, which only a cleared stage's can.

        Args:
            button: The `Auto` text Box.

        Returns:
            True when it is not greyed out.
        """
        return self.calculate_color_percentage(AUTO_LIVE_COLOUR, button) >= AUTO_LIVE_MIN

    def open_repeatable_supply_stage(self):
        """Open the furthest-right Supply stage that can be auto-battled.

        Only a cleared stage offers Auto. On a partly cleared map the last stages are locked or not yet won, so this steps left until one does.

        Returns:
            The stage `Box`, with its panel left open, or None when no stage offered Auto.
        """
        stage = self.last_supply_stage()
        tried = set()
        for _ in range(SUPPLY_TRIES):
            if not stage:
                break
            self.click(stage)
            auto = self.wait_ocr(match=AUTO, box=self.box.bottom_right, time_out=5)
            if auto and self.auto_is_live(auto[0]):
                return stage
            if not self.ocr(match=STAGE_PANEL, box=self.box.right):
                self.log_info(f'{stage.name} did not open, pressing it again')
                continue
            self.log_info(f'{stage.name} offers no Auto, trying the stage before it')
            tried.add(stage.name)
            self.back()
            self.sleep(1)
            stage = self.supply_stage_left_of(stage, tried)
        return None

    def supply_stage_left_of(self, stage, tried):
        """Find the stage before one that offered no Auto, on a map whose panel has just been closed.

        Opening a panel moves the map to put that stage towards the left, and it stays there after Esc, which brings the stage before it into view.
        The tried stage is found again by name. Its old position stands in when the name reads differently, as it does at the end of a map, where
        opening a stage does not move anything.

        Args:
            stage: The stage label `Box` just tried, from `last_supply_stage` or an earlier call.
            tried: Names of the stages already opened, so a label is not picked twice.

        Returns:
            The stage label `Box` to try next, or None when nothing further left was found.
        """
        boxes = self.ocr(box=self.box_of_screen(*STAGE_BAND), log=True)
        current = next((box for box in boxes if box.name == stage.name), stage)
        return rightmost_stage([box for box in boxes if box.name not in tried and box.x < current.x - self.width * STAGE_STEP])

    def last_supply_stage(self):
        """Scroll the Supply map to its right end and return the furthest-right stage label.

        The map can open part way along, and the last stage is the one worth running. Swiping stops once the rightmost stage stays put between two
        looks, so a map already at its end costs one swipe. That is judged by where the stage sits rather than what it reads, because Iliad's labels
        glitch as they draw and the same label reads differently from one look to the next.

        Returns:
            The rightmost stage `Box`, or None when the map showed no stage labels.
        """
        band = self.box_of_screen(*STAGE_BAND)
        previous = None
        for _ in range(STAGE_SWIPES):
            stage = rightmost_stage(self.ocr(box=band))
            if stage and previous and abs(stage.x - previous.x) <= self.width * STAGE_SETTLED:
                return stage
            previous = stage
            self.swipe_relative(0.8, 0.5, 0.2, 0.5, duration=0.5, settle_time=1)
            self.next_frame()
        return rightmost_stage(self.ocr(box=band, log=True))

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Boundary Push

    def claim_boundary_push(self):
        """Collect the Breakthrough rewards under Regular Commissions -> Boundary Push."""
        self.info_set('current_task', 'claim_boundary_push')
        if not self.open_regular_commissions():
            return self.stop_flow('Could not open Regular Commissions, skipping Boundary Push.')
        # Searched across the whole frame rather than a measured corner. The label is distinctive enough
        # that a wider search cannot match the wrong thing, and one less guessed-at box is one less way
        # for this to fail silently. Clicked by word in case OCR merges it with the entry beside it.
        if not self.click_ocr_word(BOUNDARY_PUSH, time_out=5, after_sleep=3):
            return self.stop_flow('Boundary Push is not available, skipping.', dump='boundary_push_missing')
        # Checked before opening the card. Everything past this point is navigation towards a Claim All
        # that will not be there, and the card says so up front.
        # One read of the card, used by both checks below. Nothing is clicked between them, so it is the
        # same pixels either way.
        card = self.ocr(log=True)
        progress = self.read_counter_under(REWARD_PROGRESS, boxes=card)
        if progress:
            self.tally(REWARDS_AT_START, f'{progress[0]}/{progress[1]}')
        if progress is None:
            # Said out loud rather than passed over. Going on from here reaches a Crystal Collection that
            # is not there and reports nothing to collect, which reads as a game state rather than as the
            # failed read it actually is.
            self.log_info('Could not read the Breakthrough reward progress, so going on to look.')
            self.dump_screen('boundary_push_progress_unreadable')
        elif progress[0] >= progress[1]:
            return self.stop_flow(f'Breakthrough rewards are already at {progress[0]}/{progress[1]}, nothing to collect.')
        # No sleep: `open_crystal_collection` waits for the button this opens, and its budget covers the load.
        if not self.click_card_button(BREAKTHROUGH, PROCEED, after_sleep=0, boxes=card):
            return self.stop_flow('Found no Breakthrough card to open, skipping.', dump='boundary_push_no_breakthrough')
        if not self.open_crystal_collection():
            return self.stop_flow('Could not open Crystal Collection, skipping.', dump='boundary_push_no_crystal')
        if self.wait_click_ocr(match=CLAIM_ALL, box=self.box.bottom_right, time_out=5, after_sleep=2):
            self.wait_pop_up(time_out=5, count=2)
        self.dispatch_crystals()
        self.go_home()

    def open_crystal_collection(self):
        """Open Crystal Collection from the Breakthrough card, pressing again while the press does not take.

        At the start of a season the card plays an animation lasting a few seconds, and the button is drawn throughout it without yet being live, so the
        press is accepted by nothing and the screen stays where it was. One press is therefore not proof of arrival.

        Arrival is read off Claim All, which the collection screen carries whether or not there is anything to claim, so it says the screen is up without
        also saying something about what is on it.

        Returns:
            True once the collection screen is up, False when it was never reached.
        """
        return self.press_until(
            lambda: self.wait_click_ocr(match=CRYSTAL_COLLECTION, box=self.box.bottom_right, time_out=CRYSTAL_BUTTON_TIME_OUT),
            CLAIM_ALL, box=self.box.bottom_right, what='Crystal Collection')

    def dispatch_crystals(self):
        """Send dolls out to any empty collection slot.

        The button is only on screen while a slot is empty, so nothing here has to work out how many are, and a run that finds no button has nothing to
        send rather than a problem. Claiming does not free the slots up again in the same visit, so this normally acts on the visit after a claim.

        Returns:
            True when dolls were dispatched.
        """
        if not self.wait_click_ocr(match=DISPATCH, box=self.box.bottom_right, time_out=3, after_sleep=2):
            return False
        self.log_info('dispatched dolls to the empty collection slots')
        self.wait_pop_up(time_out=5, count=2)
        return True

    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # //////////////////////////////////////////////////////////////////////////////////////////////////
    # Crew Deck

    def crew_deck(self):
        """Visit the Crew Deck stations that are switched on and not already spent, all within one visit.

        Two things make a station cheap to skip. Its setting can switch it off outright, and for the two that grant a buff the icons in the corner say from
        the entrance whether today's use has been spent - the prompt that says so only appears once the walk has been paid for, so reading the corner saves
        the trip. The flower has no icon, because watering grants no buff, so that one always costs its walk.

        What is left is walked in one visit rather than one visit each. Every walk is timed from the entrance, so the character walks back the way it came
        before the next one starts, which replaces a pair of screen loads with a few seconds of held keys. That only works while the position is known, so
        anything casting doubt on it - a station that never opened, a deck that is not walkable - falls back on leaving and re-entering.
        """
        self.info_set('current_task', 'crew_deck')
        wanted = []
        for station in STATIONS:
            if station.toggle is not None and not self.config.get(station.toggle):
                continue
            # Read before the deck is opened, so a setting that reads as nothing sensible costs no trip at all.
            try:
                wanted.append((station, walk_times(self.config.get(station.config_key), len(station.keys))))
            except ValueError:
                self.log_info(f'The {station.config_key} setting is not a list of numbers, skipping {station.label}.', notify=True)
        if not wanted:
            self.log_info('No Crew Deck station is switched on, so there is nothing to walk to.')
            return
        if not self.enter_crew_deck():
            self.log_info('Could not get into the Crew Deck, skipping the rest.', notify=True)
            self.leave_crew_deck()
            return
        # Read once and kept for the rest of the visit. An activity run later only ever lights its own icon,
        # so a stale reading can skip a trip already made but never one still owed.
        lit = self.read_activity_buffs()
        todo = []
        for station, times in wanted:
            if lit.get(station.label):
                self.log_info(f'{station.label}: its buff is already up, so not walking to it.', notify=True)
            else:
                todo.append((station, times))
        visited = 0
        for position, (station, times) in enumerate(todo):
            entry = self.walk_to_station(station, times)
            # One retry from a known spot. A second miss means the walk setting itself is off, which walking it again will not fix.
            if not entry:
                self.log_info(f'{station.label}: no prompt after walking, so fast travelling to the Lounge and walking it once more.')
                entry = self.fast_travel_to_lounge() and self.walk_to_station(station, times)
            if not entry:
                self.log_info(f'{station.label}: no prompt after walking, so the walk did not end within reach. Adjust the walk setting.', notify=True)
                self.dump_screen(f'crew_deck_{station.label}_no_prompt')
            opened = bool(entry) and self.open_station(station, entry)
            visited += bool(opened)
            self.tally(STATIONS_VISITED, f'{visited} of {len(wanted)}')
            # Nothing follows the last one, so walking home would be held keys spent on nothing before
            # backing out anyway.
            if position == len(todo) - 1:
                break
            # Both have to hold. A station that never opened leaves the character somewhere unknown, and a
            # deck that is not walkable swallows the movement keys - reversing either compounds the error
            # rather than undoing it, and every later walk would start from the wrong place.
            if opened and self.in_walkable_deck():
                back_keys, back_times = reverse_walk(station.keys, times)
                self.log_info(f'walking back to the entrance from {station.label}, holding {list(zip(back_keys, back_times))}')
                self.press_keys_sequence(back_keys, back_times, sleep_between=station.sleep_between)
                continue
            # Recovered here rather than remembered for the next pass, since nothing runs in between and
            # the next walk cannot start until the character is back at the entrance either way.
            self.log_info(f'{station.label}: not sure where the walk ended, so going back out to start the next one from a known spot.')
            self.leave_crew_deck()
            if not self.enter_crew_deck():
                self.log_info('Could not get back into the Crew Deck, skipping the rest.', notify=True)
                self.leave_crew_deck()
                return
        self.claim_recreation_points()
        self.leave_crew_deck()

    def claim_recreation_points(self):
        """Collect the Recreation Point rewards from the popup the deck's top button opens, leaving the popup closed.

        A station screen still up is backed out of by going out and back in.
        """
        def open_popup():
            # PC hides the cursor on the deck, so the button's hotkey is pressed there rather than the button.
            if self.is_adb():
                self.click(*ANDROID_RECREATION_ICON)
            else:
                self.send_key(RECREATION_KEY)
            return True

        if not self.in_walkable_deck():
            self.leave_crew_deck()
            if not self.enter_crew_deck():
                self.log_info('Recreation Points: could not get back into the Crew Deck, not claiming.', notify=True)
                return
        self.claim_from_popup(open_popup, RECREATION_PROGRESS, self.box.bottom_left, ANDROID_RECREATION_CLOSE,
                              'Recreation Points', 'crew_deck_no_recreation_popup')

    def claim_from_popup(self, open_popup, arrival, claim_box, android_close, label, shot):
        """Open a rewards popup, press its Claim All, and close it again.

        Args:
            open_popup: Presses whatever opens the popup, and returns True.
            arrival: Text that shows the popup is up.
            claim_box: Where the popup draws Claim All.
            android_close: The popup's X on an emulator, as fractions of the frame. PC closes it with Esc.
            label: What is being claimed, for the log.
            shot: The screenshot name for a popup that never opened.
        """
        if not self.press_until(open_popup, arrival, what=label):
            self.log_info(f'{label}: the popup did not open, not claiming.', notify=True)
            self.dump_screen(shot)
            return
        if self.wait_click_ocr(match=CLAIM_ALL, box=claim_box, time_out=SCREEN_SETTLE_TIME_OUT, after_sleep=2):
            self.wait_pop_up(time_out=5, count=2)
            self.log_info(f'{label}: pressed Claim All.', notify=True)
        else:
            self.log_info(f'{label}: no Claim All button on the popup.')
        if self.is_adb():
            self.click(*android_close, after_sleep=1)
        else:
            self.back(after_sleep=1)

    def in_walkable_deck(self):
        """Whether the walkable Crew Deck is on screen, in one look.

        Returns:
            True when enough of the movement key hints are up to mean the deck is back, or on an emulator when the level pill is up.
        """
        if self.is_adb():
            return bool(self.ocr(box=self.box_of_screen(*ANDROID_DECK_LEVEL_BOX), match=ANDROID_DECK_LEVEL))
        hints = self.find_boxes(self.ocr(box=self.box.top), match=DECK_KEY_HINTS)
        return len(hints) >= DECK_KEYS_NEEDED

    def is_free_layer(self, time_out=20, every_time=1):
        """Wait for the walkable deck.

        Args:
            time_out: Seconds to wait for it.
            every_time: Unused, kept to match upstream's signature.

        Returns:
            True once it is up, False when the wait ran out.
        """
        return bool(self.wait_until(self.in_walkable_deck, time_out=max(time_out, 0.01), settle_time=0))

    def leave_crew_deck(self):
        """Back out to the home screen with Escape.

        Deliberately not `go_home`. The station screens have no home button - the spot it clicks holds an info button instead, so pressing it there opens a
        panel rather than going anywhere. Backing out unwinds these screens reliably, and `is_main` answers the leave-the-deck confirmation on the way.

        A scene is skipped first if one is still playing. Escape does not exit a scene, so backing out of one means pressing it at a screen that cannot
        answer until the scene ends by itself, which reads in the log as the bot hanging. Skipped when the deck is already walkable, because a scene and
        the walkable deck cannot both be on screen.
        """
        if not self.in_walkable_deck():
            self.skip_scene('leaving the Crew Deck', time_out=SCENE_RECHECK_TIME_OUT)
        self.ensure_main(time_out=60)

    def enter_crew_deck(self):
        """Open the Crew Deck from the home screen and wait for it to become walkable.

        Returns:
            True once the walkable deck is up, False when it was not reached.
        """
        # No sleep: `is_free_layer` below waits for the walkable deck, which shows only once it has finished loading,
        # so it already covers everything this sleep was covering.
        if not self.wait_click_ocr(match=CREW_DECK, box=self.box.right, time_out=5):
            self.log_info('No Crew Deck entry on the home screen.')
            return False
        # Confirmed by the movement key hints along the top, which read the same in every language. Waiting
        # on those rather than on a title also means the deck is not merely open but finished loading.
        if not self.is_free_layer(time_out=CREW_DECK_LOAD_TIME_OUT):
            self.log_info('The Crew Deck did not finish loading into its walkable view.')
            return False
        return True

    def walk_to_station(self, station, times):
        """Walk a station's route from the entrance and wait for its interaction prompt.

        Args:
            station: The `Station` being walked to.
            times: One hold duration per movement key, from `walk_times`.

        Returns:
            The boxes that matched the prompt, or None when the walk did not end within reach.
        """
        self.log_info(f'walking to {station.label}, holding {list(zip(station.keys, times))}')
        self.press_keys_sequence(station.keys, times, sleep_between=station.sleep_between)
        self.sleep(1)
        return self.wait_ocr(match=station.prompt, time_out=STATION_PROMPT_TIME_OUT, log=True)

    def fast_travel_to_lounge(self):
        """Put the character back on the Lounge spawn point through the map, without leaving the deck.

        Returns:
            True once the walkable deck is back after the loading screen, False when any step did not show up. A failure can leave the map open, which
            backing out of the deck unwinds.
        """
        self.send_key('m')
        if not self.wait_click_ocr(match=FAST_TRAVEL, box=self.box.bottom_right, time_out=SCREEN_SETTLE_TIME_OUT):
            self.log_info('Fast travel: no Fast Travel button on the map.')
            self.dump_screen('crew_deck_no_fast_travel')
            return False
        # A page wait rather than a plain one, since the chevron is clicked by position and the panel slides in.
        lounge = self.wait_page(match=LOUNGE, box=self.box_of_screen(*FAST_TRAVEL_PANEL), time_out=SCREEN_SETTLE_TIME_OUT, log=True)
        if not lounge:
            self.log_info('Fast travel: no Lounge on the fast travel panel.')
            self.dump_screen('crew_deck_no_lounge')
            return False
        header = min(lounge, key=lambda box: box.y)
        self.click(LOUNGE_TRAVEL_X, (header.y + header.height / 2) / self.height)
        if not self.is_free_layer(time_out=CREW_DECK_LOAD_TIME_OUT):
            self.log_info('Fast travel: the Lounge did not finish loading into its walkable view.')
            return False
        return True

    def open_station(self, station, entry):
        """Interact with one station and run its activity, unless it is already spent for the day.

        Args:
            station: The `Station` being visited.
            entry: The boxes that matched its interaction prompt.

        Returns:
            True when the station was handled, whether the activity ran or was correctly skipped. False when the activity could not start.
        """
        if self.uses_left(self.prompt_line(entry)) == 0:
            self.log_info(f'{station.label}: already done today, skipping it.', notify=True)
            return True
        # Alt has to be held while clicking, because the Crew Deck hides the cursor until it is pressed.
        self.click_with_key('alt', entry, after_sleep=2)
        return getattr(self, station.action)()

    def active_dishes(self):
        """How many experimental dishes are already in effect.

        Read off the line along the bottom of the dish screen rather than the counter on any one tile. The whole bottom is OCR'd and joined, because the
        sentence is long enough that OCR sometimes breaks it in two.

        Returns:
            The number in effect, or None when the line could not be read.
        """
        text = ' '.join(box.name for box in self.ocr(box=self.box.bottom, log=True))
        active = parse_active_dishes(text)
        if active is None:
            self.log_info('could not read how many dishes are in effect, so going ahead')
        return active

    def uses_left(self, box, what='prompt'):
        """Read how many times something can still be used today, off the counter in `box`.

        OCR returns a label and its counter as separate boxes often enough that this joins everything in the region rather than trusting one box.

        Args:
            box: The region holding the counter.
            what: What is being read, for the log - a station's interaction prompt, or the flower's Water button.

        Returns:
            How many uses are left, or None when no counter could be read.
        """
        text = ' '.join(found.name for found in self.ocr(box=box, log=True))
        left = parse_uses_left(text)
        if left is None:
            self.log_info(f'no daily counter on the {what} ("{text}"), so going ahead')
        else:
            self.log_info(f'{what} "{text}" leaves {left} use(s) today')
        return left

    def prompt_line(self, entry):
        """The whole screen line a station's interaction prompt sits on, since its counter is drawn to the right of the label.

        Args:
            entry: The boxes that matched the station prompt.

        Returns:
            A `Box` spanning from the prompt to the right edge of the frame.
        """
        return Box(x=entry[0].x, y=entry[0].y, to_x=self.width, to_y=entry[0].y + entry[0].height)

    def read_activity_buffs(self):
        """Read which activity buffs are up, off the icons in the bottom-left corner of the walkable deck.

        Only ever asked once the deck is walkable, since the icons belong to that screen's HUD and a scene still playing shows none of them. A missing frame
        gives an empty answer rather than a negative one, so an unreadable corner walks every station as before instead of skipping the lot.

        Returns:
            Which stations have their buff up, by label. Missing labels mean unknown, not down.
        """
        frame = self.frame
        if frame is None:
            self.log_info('buff icons: no frame to read, so walking to every station')
            return {}
        lit, measured = {}, []
        for station in STATIONS:
            # Left out rather than answered False. A station with no icon has nothing here to read, and
            # saying its buff is down would be right only by accident.
            if station.buff_icon is None:
                continue
            # Through `box_of_screen` rather than by multiplying out the fractions, so the regions hold on
            # a window that is letterboxed as well as one that is merely a different size.
            region = self.pick(station.buff_icon, station.android_buff_icon)
            fraction = blue_fraction(self.box_of_screen(*region).crop_frame(frame))
            lit[station.label] = fraction >= BUFF_LIT_FRACTION
            # The number goes in the log beside the verdict. A reading that is wrong and one that is merely
            # close both read as "up" on their own, and a false "up" silently gives up that activity for the
            # day - so the log has to carry enough to tell a real buff from a region that has slipped.
            measured.append(f'{station.label} {"up" if lit[station.label] else "not up"} ({fraction:.3f})')
        self.log_info('buff icons: ' + ', '.join(measured))
        return lit

    def make_drink(self):
        """Make the drink Tea Time opens with already selected.

        Every drink grants a bonus and the screen preselects one, so there is nothing to choose - pressing Make takes whatever is highlighted.

        Returns:
            True when the drink was confirmed, False when either step was missing.
        """
        pressed = 0
        # Pressed again only while Make is still there. Once it has gone the screen has moved on, and its old spot is something else.
        while pressed < MAKE_PRESSES and self.wait_click_ocr(match=MAKE, box=self.box.bottom_right, time_out=5, after_sleep=2):
            pressed += 1
            # Make raises a Caution dialog - "Do you wish to make X? N time(s) remaining today" - with Cancel
            # sitting beside Confirm. Matched by name rather than clicked by position, so the wrong one of the
            # two can never be hit. Nothing is made until this lands.
            if self.wait_click_ocr(match=CONFIRM, box=self.box.bottom, time_out=6, after_sleep=2):
                self.finish_activity('Tea Time', topics=True)
                return True
        if not pressed:
            self.log_info('Tea Time: no Make button on the drink screen.', notify=True)
            return False
        self.log_info('Tea Time: the Make confirmation never appeared, so no drink was made.', notify=True)
        self.dump_screen('crew_deck_Tea_Time_no_confirm')
        return False

    def cook_dish(self):
        """Cook a dish from the first two ingredients, then invite whichever doll is preselected.

        Neither choice matters here - the dish is wanted for the buff it grants, not for itself - so this takes the first two ingredients and the doll the
        screen already highlights. The ingredient tiles carry counts rather than names, so they are clicked by position.

        Returns:
            True when the invite was confirmed or there was nothing to cook, False when a step was missing.
        """
        if active := self.active_dishes():
            self.log_info(f'Delicious Cuisine: {active} dish(es) already in effect, so nothing to cook.', notify=True)
            return True
        for spot in INGREDIENT_SPOTS:
            self.click_relative(*spot, after_sleep=0.6)
        if not self.wait_click_ocr(match=NEXT, box=self.box.bottom_right, time_out=5, after_sleep=2):
            self.log_info('Delicious Cuisine: no Next button, so the ingredients probably did not take.', notify=True)
            self.dump_screen('crew_deck_Delicious_Cuisine_no_next')
            return False
        # Next opens the Invite Doll step, which already has a doll selected. Matching the single word
        # rather than "Confirm Invite" survives OCR splitting the label, and within the bottom right of
        # this screen that word belongs to no other button.
        if not self.wait_click_ocr(match=INVITE, box=self.box.bottom_right, time_out=6, after_sleep=2):
            self.log_info('Delicious Cuisine: no Confirm Invite button on the Invite Doll step.', notify=True)
            self.dump_screen('crew_deck_Delicious_Cuisine_no_invite')
            return False
        self.finish_activity('Delicious Cuisine')
        return True

    def close_flower_screen(self):
        """Back out of the flower screen until the walkable deck is up again.

        Not `finish_activity`, which watering has nothing for - there is no scene, so that would spend its whole start budget waiting for a Skip that never
        comes. The deck is checked before each press rather than after, because Escape at the walkable deck raises the leave-the-deck
        confirmation, which is the opposite of what the walk back needs.

        Each press is followed by waiting for the deck rather than a fixed pause. The watering animation swallows Escape while it plays, so the press that
        lands is rarely the first, and a flat gap either gives up inside the animation or spends its whole budget on a screen that closed immediately.

        Returns:
            True once the walkable deck is back, False when it never came.
        """
        for _ in range(MAX_FLOWER_CLOSES):
            if self.in_walkable_deck():
                return True
            self.back()
            if self.wait_until(self.in_walkable_deck, time_out=FLOWER_CLOSE_TIME_OUT):
                return True
        # Said out loud rather than returned into nothing. The screen staying up is not fatal - backing out
        # of the deck unwinds it - but a run that quietly believes it is standing on the walkable deck when
        # it is not will walk its next route from the wrong place.
        self.log_info('Water Flower: the flower screen did not close, so backing out of the deck will have to unwind it.', notify=True)
        return False

    def claim_planting_rewards(self):
        """Claim the flower's planting rewards when the gift banner says some are waiting, leaving the popup closed."""
        banner = self.ocr(box=self.box.bottom_left, match=PLANTING_CLAIMABLE)
        if not banner:
            return

        def open_popup():
            self.click((banner[0].x / self.width) - PLANTING_ICON_OFFSET, (banner[0].y + banner[0].height / 2) / self.height)
            return True

        self.claim_from_popup(open_popup, PLANTING_REWARDS, self.box.bottom_right, ANDROID_PLANTING_CLOSE,
                              'Planting rewards', 'crew_deck_Water_Flower_no_rewards_popup')

    def tend_flower(self):
        """Have a Doll tend the flower when the button is unlocked, and skip the conversation that follows."""
        corner = self.box.bottom_right
        # Watering covers the screen with an animation and sometimes Items Obtained, so the button is waited back first.
        self.wait_until(lambda: self.ocr(box=corner, match=INVITE_DOLL), post_action=lambda: self.wait_pop_up(time_out=5, count=1),
                        time_out=FLOWER_SETTLE_TIME_OUT)
        # One read is enough on a settled screen, so a locked button costs no wait.
        unlocked = self.ocr(box=corner, match=TEND_FLOWER)
        if not unlocked:
            self.log_info('Water Flower: tending the flower is not unlocked.')
            return
        self.sleep(BUTTON_PAUSE)
        self.click(unlocked[0], after_sleep=2)
        if not self.wait_click_ocr(match=CONFIRM_BUTTON, box=corner, time_out=SCREEN_SETTLE_TIME_OUT, after_sleep=2):
            self.log_info('Water Flower: no Confirm button to invite a Doll.', notify=True)
            self.dump_screen('crew_deck_Water_Flower_no_confirm')
            return
        self.wait_ocr(match=SKIP, box=self.box.top_right, time_out=ACTIVITY_START_TIME_OUT)
        if not self.skip_scene('Water Flower'):
            self.log_info('Water Flower: invited a Doll, but no conversation to skip appeared.', notify=True)
            self.dump_screen('crew_deck_Water_Flower_no_skip')
            return
        self.wait_pop_up(time_out=5, count=2)
        self.log_info('Water Flower: a Doll tended the flower.', notify=True)

    def water_flower(self):
        """Claim any planting rewards, water the flower unless today's watering is used, then have a Doll tend it if that is unlocked.

        The flower grows on a daily count rather than granting a buff, so nothing at the deck entrance says whether this has been done - the counter under
        the Water button is the only thing that does, and it sits behind the walk.

        Returns:
            True when the flower was watered or was already watered today, False when the Water button was not on screen or the press did not take.
        """
        counter = self.box_of_screen(*self.pick(WATER_COUNTER_BAND, ANDROID_WATER_COUNTER_BAND))
        button = self.box_of_screen(*self.pick(WATER_BUTTON_BAND, ANDROID_WATER_BUTTON_BAND))
        self.claim_planting_rewards()
        if self.uses_left(counter, 'Water button') == 0:
            self.log_info('Water Flower: already watered today, so nothing to do.', notify=True)
            watered = True
        elif not self.wait_click_ocr(match=WATER, box=button, time_out=5, after_sleep=2):
            self.log_info('Water Flower: no Water button on the flower screen.', notify=True)
            self.dump_screen('crew_deck_Water_Flower_no_button')
            watered = False
        else:
            watered = self.confirm_watered(counter, button)
        self.tend_flower()
        # One call rather than one per branch, so the screen cannot be left open by a path that forgets it.
        self.close_flower_screen()
        return watered

    def confirm_watered(self, counter, button):
        """Check that pressing Water took, since the press is the one step that can quietly not take.

        A press that took covers the flower screen, first with a full-screen "Watering..." and then with Items Obtained when the watering pays out. That
        popup stays until something is pressed, so waiting longer would not bring the counter back. A swallowed press leaves the screen as it was, so a
        counter and a button that have both gone mean the press landed.

        Args:
            counter: The band under the Water button that holds its uses-left counter.
            button: The band holding the Water button.

        Returns:
            True when the counter shows today's watering used, the screen is covered, or the counter alone could not be read. False when it still shows it
            unused.
        """
        left = None
        for attempt in range(WATER_CONFIRM_READS):
            if attempt:
                self.sleep(WATER_CONFIRM_PAUSE)
            left = self.uses_left(counter, 'Water button')
            # The counter goes first, so a Water button OCR happened to miss cannot call a dry flower watered.
            if left == 0 or (left is None and not self.ocr(box=button, match=WATER)):
                self.log_info('Water Flower: watered.', notify=True)
                return True
        # Taken on trust. The press landed on a Water button that was there, and a missed counter is not a dry flower.
        if left is None:
            self.log_info('Water Flower: pressed Water, but the counter could not be read to confirm it.', notify=True)
            return True
        self.log_info("Water Flower: pressed Water, but the counter still shows today's watering unused.", notify=True)
        self.dump_screen('crew_deck_Water_Flower_did_not_take')
        return False

    def finish_activity(self, label, topics=False):
        """Clear the scenes and summaries that follow an activity, and record anything left unrecognised.

        Committing an activity plays one or more scenes, each offering Skip in the top right, and ends on a reward summary behind a Confirm. The drink plays
        one scene and the dish two, and skipping can raise a confirmation of its own, so this alternates between the two buttons until neither is on screen
        rather than assuming a fixed number of either.

        The loop ends on the walkable deck coming back, which is positive proof the activity is over and costs one look. Falling out of the bottom instead -
        finding neither button - is the unexplained ending, and that one is dumped so a run says what was left on screen rather than leaving it assumed.

        The dish's closing screen puts `To Battle!` next to Confirm, so the Confirm is matched by name. Clicking either by position would be a coin flip
        between finishing and starting a battle.

        Args:
            label: The station name, for the log and the screenshot filename.
            topics: Whether the scene offers talk topics to pick from before it is skipped. Only Tea Time does.
        """
        # The scene does not start the instant the activity is committed - the game plays a transition
        # first, and a loop that looks during it finds nothing and concludes the activity is already over.
        # Waited on Skip alone rather than on Skip or Confirm, because the Caution dialog's own Confirm can
        # still be fading when this is reached and would satisfy the wait without the scene having started.
        if not self.wait_ocr(match=SKIP, box=self.box.top_right, time_out=ACTIVITY_START_TIME_OUT):
            self.log_info(f'{label}: no scene started, clearing whatever is on screen instead')
        for _ in range(MAX_ACTIVITY_SCREENS):
            # Asked first, and before anything is waited for. Every other ending here has to be established
            # by failing to find something, which costs that look's whole budget each time it is asked.
            if self.in_walkable_deck():
                self.log_info(f'{label}: back in the Crew Deck, so the activity is done')
                return
            skipped = self.skip_scene(label, topics=topics)
            # The first pass sees the scene through to its end, so a later one only clears what follows it.
            topics = False
            # A skip pass that found nothing has already waited out its own budget at a screen that did not
            # change, so the summary check does not need to be patient as well - a Confirm worth clicking
            # would have been there throughout. Only a pass that skipped something is followed by a screen
            # still in motion, and that one keeps the full budget.
            confirm_time_out = SUMMARY_CONFIRM_TIME_OUT if skipped else QUIET_CONFIRM_TIME_OUT
            confirmed = self.confirm_summary(label, time_out=confirm_time_out)
            if not skipped and not confirmed:
                break
        self.wait_pop_up(time_out=10, count=3)
        self.dump_screen(f'crew_deck_{label}_after')

    def skip_scene(self, label, time_out=SCENE_SKIP_TIME_OUT, topics=False):
        """Press Skip until it stops appearing.

        One press is not always enough. The dish ends on a line of dialogue, where Skip advances rather than exits, so it takes a press per line. Each look
        is short, so the passes that find nothing cost little and the loop ends as soon as the scene does.

        Args:
            label: The station name, for the log.
            time_out: How long each look waits for Skip. Callers checking a screen that should already be settled pass a shorter one, since a scene that is
                playing offers Skip straight away and only a scene mid-transition needs waiting for.
            topics: Pick a talk topic not picked before, if the scene offers any, instead of skipping past the choice.

        Returns:
            How many times Skip was pressed.
        """
        presses = 0
        for _ in range(MAX_SCENE_SKIPS):
            # Looked for until the choice has been seen once. The bubbles can still be fading out after a click,
            # and a second look would take one of the others for a fresh choice and click it over the dialogue.
            if topics and self.pick_new_topic(label, first=not presses):
                topics = False
                continue
            if not self.wait_click_ocr(match=SKIP, box=self.box.top_right, time_out=time_out, after_sleep=2):
                break
            presses += 1
        if presses:
            self.log_info(f'{label}: pressed Skip {presses} time(s)')
        return presses

    def pick_new_topic(self, label, first=True):
        """Click a talk topic that does not carry the green check of one picked on an earlier visit.

        Args:
            label: The station name, for the log.
            first: Whether this is the scene's first look, which waits for the bubbles to animate in rather than reading once.

        Returns:
            True when the scene offered topics, whether one was clicked or every one had been picked before. False when none were on screen.
        """
        band = self.box_of_screen(*TOPIC_BAND)
        offered = self.wait_ocr(match=TOPIC, box=band, time_out=TOPIC_TIME_OUT) if first else self.ocr(match=TOPIC, box=band)
        frame = self.frame
        if not offered or frame is None:
            return False
        fresh = next((topic for topic in offered if not self.topic_is_picked(topic, frame)), None)
        if fresh is None:
            self.log_info(f'{label}: every topic offered has been picked before, so skipping instead')
            return True
        self.log_info(f'{label}: picking the topic "{fresh.name}"')
        self.sleep(BUTTON_PAUSE)
        self.click(fresh, after_sleep=2)
        return True

    def topic_is_picked(self, topic, frame):
        """Whether a talk topic carries the green check of one picked on an earlier visit.

        Args:
            topic: The topic's OCR box, which covers its text but not the rest of its bubble.
            frame: The frame the topic was read off.

        Returns:
            True when the stretch of bubble past the text holds the check.
        """
        check = Box(topic.x + topic.width, topic.y, int(self.width * TOPIC_CHECK_REACH), topic.height)
        return green_fraction(check.crop_frame(frame)) >= TOPIC_PICKED_FRACTION

    def confirm_summary(self, label, time_out=SUMMARY_CONFIRM_TIME_OUT):
        """Press Confirm until it stops appearing.

        One press is not proof it took. The button animates in, and a click landing before it has settled is swallowed, leaving the summary up with nothing
        having happened. Pressing until the button is gone covers that without the loop above having to spend a whole extra pass discovering it.

        Re-read and matched by name every time rather than simply clicked twice. The dish's closing screen puts `To Battle!` beside Confirm, so a second
        click at the same spot once the summary has closed would be a coin flip between doing nothing and starting a battle.

        Args:
            label: The station name, for the log.
            time_out: How long the first look waits for Confirm. Later looks are always brief, since by then the screen has been clicked and waited on and
                a button still there is there to stay.

        Returns:
            How many times Confirm was pressed.
        """
        presses = 0
        for _ in range(MAX_SUMMARY_CONFIRMS):
            if not self.wait_click_ocr(match=CONFIRM, box=self.box.bottom, time_out=time_out, after_sleep=2):
                break
            presses += 1
            time_out = QUIET_CONFIRM_TIME_OUT
        if presses:
            self.log_info(f'{label}: pressed Confirm {presses} time(s)')
        return presses
