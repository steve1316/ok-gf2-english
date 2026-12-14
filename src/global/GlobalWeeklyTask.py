import re

from src.region import GLOBAL_CHECKS_GROUP, GLOBAL_CHECKS_ICON
from src.task_icons import ORANGE, two_tone

from .BaseGlobalTask import CLAIM_ALL, PROCEED, REWARDS_AT_START, BaseGlobalTask

# Left rail of Regular Commissions. The card this opens is headed "Standard Battle", so the rail entry is
# the only text on that screen naming the mode, and it carries the "Attempts: n/3" tally as well.
BOSS_FIGHT = re.compile(r'Boss Fight', re.I)

# How long to let the three attempts play out. Shorter than the event Supply budget because Boss Fight is
# capped at three battles where an event run can be many. A guess until a real run says otherwise.
BOSS_BATTLE_TIME_OUT = 300

# Left rail of Regular Commissions. Peak Value Assessment wraps onto two lines there, so it is matched
# on the distinctive first two words rather than the full name.
PEAK_VALUE = re.compile(r'Peak Value', re.I)

# The card's reward tally, "Rewards" over an "n of m". Anchored to the whole word because the same card
# carries "Rewards Reset In 6 days 11 hours" in its top-right corner - an unanchored pattern matches that
# heading just as well, and whichever OCR returned first would decide which numbers got read.
REWARDS = re.compile(r'^Rewards$', re.I)

# The reward popup on the Peak Value screen. It opens by itself the first time the screen is reached each
# week, so this is normally only needed when that has already happened and the popup was closed without
# claiming - after which it does not open itself again. The button wraps onto two lines that OCR splits, so
# it is matched on its first word, and looked for in the bottom left, where the popup's own centred title
# of the same name cannot be mistaken for it.
PERIODIC_RETURNS = re.compile(r'Periodic', re.I)
# How long to let the popup open on its own before going to the button for it. Covers the Peak Value screen
# loading too, since the press that gets here does not sleep afterwards - the seconds it used to spend blind
# are spent watching for the popup instead, which ends as soon as the popup is up rather than always. On the emulator it was readable 1.5s after
# Proceed. A week where it already opened waits this out in full, so it is kept at a little over twice that.
PERIODIC_POPUP_TIME_OUT = 4

# The counts these flows show as rows on their single-flow tasks.
ATTEMPTS_AT_START = 'Attempts used at start'

# The flows this task performs: (config key, method, settings text). See `GlobalDailyTask.FLOWS`.
FLOWS = (
    ('Run Boss Fight', 'boss_fight',
     'Spends every remaining Boss Fight attempt through Auto Mode, which costs Expenditure. Does not fight anything by hand.'),
    ('Claim Peak Value Rewards', 'claim_peak_value',
     'Collects the rewards from Peak Value Assessment. Does not fight anything.'),
)


class GlobalWeeklyTask(BaseGlobalTask):
    """Weekly modes on the Global client that the in-game Loop does not cover.

    Boss Fight spends its attempts through the game's own Auto Mode, so neither flow here needs combat handling. Expansion Drills is not covered yet.
    """

    def __init__(self, *args, **kwargs):
        """Build the task and describe it for the sidebar.

        Args:
            *args: Passed to the framework task.
            **kwargs: Passed to the framework task.
        """
        super().__init__(*args, **kwargs)
        self.name = 'Global Weekly'
        self.icon = two_tone('weekly', ORANGE)
        self.group_name = GLOBAL_CHECKS_GROUP
        self.group_icon = GLOBAL_CHECKS_ICON
        self.description = 'Runs Boss Fight and collects the Peak Value Assessment rewards.'
        self.support_schedule_task = True
        self.register_flows(FLOWS)

    def run(self):
        """Run every enabled weekly flow, in the order `FLOWS` lists them."""
        self.run_flows(FLOWS, 'Global Weekly')

    def boss_fight(self):
        """Spend every remaining Boss Fight attempt through the game's own Auto Mode.

        The attempts tally sits on the rail entry rather than on the card, so whether there is anything left to run is known before the mode is opened at all.
        Auto Mode does the fighting, so this spends attempts but never plays a battle itself.
        """
        self.info_set('current_task', 'boss_fight')
        if not self.open_commission_mode(BOSS_FIGHT):
            return self.stop_flow('Could not reach Boss Fight in Regular Commissions, skipping.')
        # One read of the screen, used for both the tally and the Proceed on the card it brought up. Nothing is
        # clicked between them, so it is the same pixels either way.
        card = self.ocr(log=True)
        attempts = self.read_counter_under(BOSS_FIGHT, boxes=card)
        if attempts:
            self.tally(ATTEMPTS_AT_START, f'{attempts[0]}/{attempts[1]}')
        if attempts is None:
            # Said out loud rather than passed over, so a failed read does not get reported as a game state.
            self.log_info('Could not read the Boss Fight attempts, so going on to look.')
            self.dump_screen('boss_fight_attempts_unreadable')
        elif attempts[0] >= attempts[1]:
            # Peak Value is on this same rail, so going home would walk back to a screen that never left.
            return self.stop_flow(f'Boss Fight attempts are already at {attempts[0]}/{attempts[1]}, nothing to run.', home=False)
        # No sleep: the wait for the Auto button below covers this screen loading.
        if not self.click_card_button(BOSS_FIGHT, PROCEED, after_sleep=0, boxes=card):
            return self.stop_flow('Found no Boss Fight card to open, skipping.', dump='boss_fight_no_card')
        if not self.run_auto_battles(BOSS_BATTLE_TIME_OUT):
            return self.stop_flow('Could not run the Boss Fight auto battles.', dump='boss_fight_auto_battles')
        self.go_home()

    def claim_peak_value(self):
        """Collect the Peak Value Assessment rewards.

        Selecting the mode in the left rail only brings up its card - the rewards are two screens further in, behind the card's own Proceed and the popup
        that follows it. An earlier version looked for a Claim All on the card itself and reported finding none, which read as there being nothing to claim
        rather than as never having gone to look.

        Running the Extreme Peak stages needs combat handling and is deliberately left out.
        """
        self.info_set('current_task', 'claim_peak_value')
        if not self.open_commission_mode(PEAK_VALUE):
            return self.stop_flow('Could not reach Peak Value Assessment in Regular Commissions, skipping.')
        # One read of the card, used for both the tally and the Proceed below it. Nothing is clicked
        # between them, so it is the same pixels either way.
        card = self.ocr(log=True)
        rewards = self.read_counter_under(REWARDS, boxes=card)
        if rewards:
            self.tally(REWARDS_AT_START, f'{rewards[0]}/{rewards[1]}')
        if rewards is None:
            # Said out loud rather than passed over, so a failed read does not get reported as a game state.
            self.log_info('Could not read the Peak Value reward tally, so going on to look.')
            self.dump_screen('peak_value_rewards_unreadable')
        elif rewards[0] >= rewards[1]:
            # Parked for the same reason as Boss Fight above, so the two read the same way in either order.
            return self.stop_flow(f'Peak Value rewards are already at {rewards[0]}/{rewards[1]}, nothing to collect.', home=False)
        # Extreme Peak sits directly below with an identical Proceed, so the card is named rather than the
        # button clicked by whichever OCR returned first.
        # No sleep: `open_periodic_returns` waits for the popup this leads to, and its budget covers the load.
        if not self.click_card_button(PEAK_VALUE, PROCEED, after_sleep=0, boxes=card):
            return self.stop_flow('Found no Peak Value card to open, skipping.', dump='peak_value_no_card')
        if not self.open_periodic_returns():
            return self.stop_flow('No Periodic Returns rewards to claim.', dump='peak_value_no_returns')
        if self.wait_click_ocr(match=CLAIM_ALL, box=self.box.bottom_right, time_out=5, after_sleep=2):
            self.wait_pop_up(time_out=5, count=2)
        else:
            self.log_info('The Periodic Returns popup is open but carries no Claim All.', notify=True)
        # The popup covers the home button, so leaving it open wastes both presses and ends in backing out with Escape.
        self.back(after_sleep=1)
        self.go_home()

    def open_periodic_returns(self):
        """Get the Periodic Returns popup on screen.

        It opens by itself the first time the Peak Value screen is reached in a week. Once that has happened it does not open itself again, even when the
        rewards were never claimed, so a run that finds no popup goes to the button in the bottom left for it rather than concluding there is nothing there.

        Returns:
            True once the popup is up.
        """
        if self.wait_ocr(match=CLAIM_ALL, box=self.box.bottom_right, time_out=PERIODIC_POPUP_TIME_OUT):
            return True
        self.log_info('The Periodic Returns popup did not open itself, opening it from the button.')
        if not self.wait_click_ocr(match=PERIODIC_RETURNS, box=self.box.bottom_left, time_out=5, after_sleep=2):
            return False
        return bool(self.wait_ocr(match=CLAIM_ALL, box=self.box.bottom_right, time_out=PERIODIC_POPUP_TIME_OUT))
