# Run from the repository root: python src/app.py
import dash
from dash import html
import dash_bootstrap_components as dbc

from components import navbar, footer, theme
from components.demo_banner import demo_banner
from config import settings
from core import db, plot_theme

# Before any page loads: create or update the database (moving an old
# root.csv into it on the first run) and set the look of every chart.
db.init_db()
plot_theme.register()

# Initialize the app. Colors, fonts and borders are in assets/theme.css,
# which Dash loads automatically.
app = dash.Dash(
    __name__,
    use_pages=True,
    external_stylesheets=[
        dbc.themes.BOOTSTRAP,
        dbc.icons.BOOTSTRAP,
        "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css",
    ],
    suppress_callback_exceptions=True,
    title='moneyTracker'
)
app.index_string = theme.INDEX_STRING  # sets light or dark before the page draws

# Refuse oversized requests before they are read. Each statement is also
# capped at MAX_UPLOAD_BYTES (core/importer.py); this leaves room for a few
# statements in one upload.
app.server.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

# In the demo, each visitor works on a copy of the demo data of their own
if settings.DEMO_MODE:
    from core.demo import sandbox
    sandbox.install(app.server)

def serve_layout():
    return html.Div(
        [
            *theme.stores(),
            navbar,
            dbc.Container(
                [demo_banner(), dash.page_container],
                class_name='my-4'
            ),
            footer
        ]
    )

app.layout = serve_layout

if __name__ == '__main__':
    app.run(debug=True)
