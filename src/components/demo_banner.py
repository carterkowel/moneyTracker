import dash_bootstrap_components as dbc

from config import settings


def demo_banner(what="Importing and editing are switched off."):
    """In demo mode, a banner saying so; otherwise None."""
    if not settings.DEMO_MODE:
        return None
    return dbc.Alert(f"This is a demo with simulated data. {what}", color="info", className="text-center mb-3")
