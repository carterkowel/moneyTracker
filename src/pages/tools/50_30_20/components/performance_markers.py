from dash import html
import dash_bootstrap_components as dbc

def performance_markers():
    return dbc.Row([
        dbc.Col(html.Div(id="needs-performance"), md=4),
        dbc.Col(html.Div(id="wants-performance"), md=4),
        dbc.Col(html.Div(id="savings-performance"), md=4),
    ], className="g-4 my-2")
