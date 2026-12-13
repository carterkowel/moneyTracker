'''
This file creates the 404 not found page.
'''


import dash
from dash import dcc, html

dash.register_page(__name__, path='/404')

layout = html.Div(
    [
        html.H1('Page not found'),
        html.P("There's no page at this address.", className='text-secondary'),
        html.Div(
            dcc.Link('Go to the Overview', href='/')
        )
    ]
)