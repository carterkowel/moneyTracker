# Import Packages
import dash
from dash import html
import dash_bootstrap_components as dbc

from components import navbar, footer

# Initialize the app
app = dash.Dash(
    __name__,
    use_pages=True,
    external_stylesheets=[
        dbc.themes.CERULEAN,
        dbc.icons.BOOTSTRAP,
        "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css",
    ],
    suppress_callback_exceptions=True,
    title='Expense Tracker App'
)

# Refuse oversized requests before they are read. Each statement is also
# capped at MAX_UPLOAD_BYTES (utils/statement_processor.py); this leaves room
# for a few statements in one upload.
app.server.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

def serve_layout():
    return html.Div(
        [
            navbar,
            dbc.Container(
                dash.page_container,
                class_name='my-2'
            ),
            footer
        ]
    )

app.layout = serve_layout

if __name__ == '__main__':
    app.run(debug=True)
