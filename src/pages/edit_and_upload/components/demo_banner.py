import dash_bootstrap_components as dbc

from config.settings import DEMO_MODE

def get_demo_banner():
    """
    A banner saying this is the demo, in demo mode; otherwise None.
    """
    if DEMO_MODE:
        return dbc.Alert(
            "This is a demo with simulated data. Uploading and editing are switched off.",
            color="info",
            dismissable=False,
            className="text-center mb-3"
        )
    return None
