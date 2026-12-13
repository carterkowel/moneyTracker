from dash import html, dcc

from core.importer import MAX_UPLOAD_BYTES

def upload_statements(disabled=False):
    return html.Div([
        html.H4("Upload statements"),

        dcc.Upload(
            id='upload-data',
            children=html.Div([
                html.Div([
                    'Drop statements here or ',
                    html.Span('choose files', className="link-primary text-decoration-underline"),
                ]),
                html.Div(
                    f"BMO or Scotia CSV exports, or BMO PDF statements, up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB each",
                    className="small mt-1"
                ),
            ]),
            className="mt-dropzone",
            style_active={"borderColor": "#1F3A5F", "borderStyle": "solid", "backgroundColor": "#E8EDF3"},
            accept=".csv,.pdf",
            max_size=MAX_UPLOAD_BYTES,
            multiple=True,
            disabled=disabled
        ),

        html.Div(id='upload-output', className="mt-report")
    ])
