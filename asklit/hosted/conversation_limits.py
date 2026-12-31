"""Limits on hosted conversations; separate from model-call and spending quotas."""

DEFAULT_TURN_LIMIT = 12
MAX_TURN_LIMIT = 100


def effective_turn_limit(organization, bot):
    """A live approval ceiling also applies to already published conversations."""
    return min(organization.conversation_turn_ceiling, bot.conversation_turn_limit)
