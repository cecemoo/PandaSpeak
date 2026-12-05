from django import template

from subscription.cash_referrals import cash_referral_context

register = template.Library()


@register.inclusion_tag("subscription/_refer_earn_card.html", takes_context=True)
def refer_earn_card(context):
    """Render the Refer & Earn cash referral card for the logged-in user."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"hide_refer_earn_card": True}
    return cash_referral_context(request)
