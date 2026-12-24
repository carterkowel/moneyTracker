from dash import callback, Output, Input, State
import dash_bootstrap_components as dbc

from components import theme


def _link(label, href):
    return dbc.NavItem(dbc.NavLink(label, href=href, active="exact"))


navbar = dbc.Navbar(
    dbc.Container(
        [
            dbc.NavbarBrand("moneyTracker", href="/"),
            dbc.NavbarToggler(id='navbar-toggler', n_clicks=0),
            dbc.Collapse(
                dbc.Nav(
                    [
                        _link("Overview", "/"),
                        _link("Transactions", "/transactions"),
                        _link("Import", "/import"),
                        dbc.DropdownMenu(
                            label="Tools",
                            nav=True,
                            in_navbar=True,
                            children=[
                                dbc.DropdownMenuItem("Card comparison", href="/tools/cards"),
                                dbc.DropdownMenuItem("Budget (50/30/20)", href="/tools/50_30_20"),
                                dbc.DropdownMenuItem("Recurring charges", href="/tools/recurring"),
                                dbc.DropdownMenuItem("What-if planner", href="/tools/whatif"),
                            ],
                        ),
                        _link("Settings", "/settings"),
                        _link("Help", "/help"),
                        theme.menu(),
                    ],
                    className="ms-auto",
                    navbar=True
                ),
                id='navbar-collapse',
                navbar=True
            ),
        ]
    ),
    color="var(--mt-surface)",  # the panels' color, in either theme
    dark=False,
    className="mt-navbar",
)


# Opens and closes the menu on small screens
@callback(
    Output('navbar-collapse', 'is_open'),
    Input('navbar-toggler', 'n_clicks'),
    State('navbar-collapse', 'is_open'),
)
def toggle_navbar_collapse(n, is_open):
    if n:
        return not is_open
    return is_open
