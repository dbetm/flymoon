import os
from typing import List

from pushbullet import Pushbullet

from src import logger
from src.constants import MAX_NUM_ITEMS_TO_NOTIFY, TARGET_TO_EMOJI, PossibilityLevel


async def send_notifications(flight_data: List[dict], target: str) -> None:
    """Send a notification with the possible transits. Send a maximum of 5 medium-high
    possible transits.
    """
    API_TOKEN = os.getenv("PUSH_BULLET_API_KEY")

    if not API_TOKEN:
        logger.warning("No API token to send notifications, skipping...")
        return

    possible_transits_data = list()

    for flight in flight_data:
        if flight["possibility_level"] in (
            PossibilityLevel.MEDIUM.value,
            PossibilityLevel.HIGH.value,
        ):
            possible_transits_data.append(
                f"{flight['id']} in {flight['eta']} min."
                f" {flight['origin']}->{flight['destination']}"
                f" ∑△{flight['angular_separation']}"
            )

        if len(possible_transits_data) >= MAX_NUM_ITEMS_TO_NOTIFY:
            break

    if len(possible_transits_data) == 0:
        logger.warning("No transits to notify, skipping...")
        return

    pb = Pushbullet(API_TOKEN)

    body_message = "\n".join(possible_transits_data)
    emoji = TARGET_TO_EMOJI.get(target, "")

    transit_txt = "transit" if len(possible_transits_data) == 1 else "transits"

    response = pb.push_note(
        title=f"{len(possible_transits_data)} possible {transit_txt} {emoji}",
        body=body_message,
    )

    logger.info("notification sent!")


def send_test_notification() -> None:
    """Send a test notification to check the push notification setup."""
    API_TOKEN = os.getenv("PUSH_BULLET_API_KEY")

    if not API_TOKEN:
        raise ValueError("PUSH_BULLET_API_KEY is not set in .env")

    pb = Pushbullet(API_TOKEN)
    pb.push_note(
        title="Flymoon test notification 🌙",
        body="If you can read this, push notifications are working.",
    )

    logger.info("test notification sent!")
