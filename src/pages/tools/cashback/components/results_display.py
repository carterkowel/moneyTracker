from dash import html

def results_display_section():
    return html.Div([
        html.H4("Net value"),
        html.Div("Cashback earned in a year, minus the annual fee.", className="small text-secondary mb-2"),
        html.Div(id="net-value", className="fs-2 fw-semibold"),
        html.Div(id="net-value-subtext", className="small text-secondary mt-1")
    ])
