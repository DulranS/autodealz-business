"""
Discord webhook dispatch.

Mirrors the original AutoDealz's final step: post structured deal summaries
to a Discord channel via webhook. If no webhook URL is configured, this falls
back to printing the message - so the project runs and is demoable without
requiring the user to set up a Discord server first.
"""

import os
import requests


def format_deal_message(evaluation: dict, listing: dict) -> str:
    return (
        f"**{evaluation['verdict'].upper().replace('_', ' ')}** — {listing['title']}\n"
        f"Price: LKR {listing['price_lkr']:,.0f} | "
        f"Est. market value: LKR {evaluation['market_value_estimate_lkr']:,.0f}\n"
        f"ROI score: {evaluation['roi_score']}/100\n"
        f"Reasoning: {evaluation['reasoning']}\n"
        f"Red flags: {', '.join(evaluation['red_flags']) or 'none'}\n"
        f"Link: {listing['url']}"
    )


def dispatch(message: str) -> bool:
    """
    Send a formatted deal message to Discord via webhook.
    Returns True if sent (or printed in dry-run mode), False on failure.
    """
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")

    if not webhook_url:
        print("--- [DRY RUN, no DISCORD_WEBHOOK_URL set] ---")
        print(message)
        print("---------------------------------------------")
        return True

    try:
        resp = requests.post(webhook_url, json={"content": message}, timeout=10)
        resp.raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"Discord dispatch failed: {e}")
        return False
