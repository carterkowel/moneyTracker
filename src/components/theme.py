"""
Light or dark. The choice (match the system, light or dark) is kept in the
browser, not on the server. The theme it comes to is set on <html
data-bs-theme="..."> before the page draws, so a dark page never flashes
light, and kept in the mt-theme store for the callbacks that draw charts.
"""
import dash_bootstrap_components as dbc
from dash import Input, Output, clientside_callback, dcc, html

CHOICE = "mt-theme-choice"  # 'system', 'light' or 'dark'; None until one is picked
THEME = "mt-theme"  # 'light' or 'dark'
ITEMS = {"theme-system": ("Match the system", "system"), "theme-light": ("Light", "light"),
         "theme-dark": ("Dark", "dark")}

# In <head>, before the stylesheets. dcc.Store keeps a value in localStorage as JSON, under its id.
HEAD_SCRIPT = f"""<script>
(function () {{
    var choice = null;
    try {{ choice = JSON.parse(window.localStorage.getItem("{CHOICE}")); }} catch (e) {{}}
    var dark = choice === "dark" ||
        (choice !== "light" && !!window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
}})();
</script>"""

INDEX_STRING = """<!DOCTYPE html>
<html lang="en">
    <head>
        {%metas%}
        <title>{%title%}</title>
        {%favicon%}
        """ + HEAD_SCRIPT + """
        {%css%}
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
    </body>
</html>"""


def stores():
    return [dcc.Store(id=CHOICE, storage_type="local"), dcc.Store(id=THEME)]


def menu():
    """The navbar's theme menu: an icon, with its name in words on a phone's opened menu."""
    return dbc.DropdownMenu(
        label=[html.I(className="bi bi-circle-half", **{"aria-hidden": "true"}),
               html.Span("Theme", className="mt-theme-label")],
        children=[dbc.DropdownMenuItem(label, id=item_id) for item_id, (label, _) in ITEMS.items()],
        nav=True,
        in_navbar=True,
        align_end=True,
        toggle_class_name="mt-theme-toggle",
    )


# The theme the choice comes to, on the page and in the store. When the choice is to
# match the system, a change in the system's setting switches the page too.
clientside_callback(
    """
    function (choice) {
        const media = window.matchMedia('(prefers-color-scheme: dark)');
        const resolve = () => window.mtThemeChoice === 'dark' ||
            (window.mtThemeChoice !== 'light' && media.matches) ? 'dark' : 'light';
        window.mtThemeChoice = choice;
        if (!window.mtThemeWatching) {
            window.mtThemeWatching = true;
            media.addEventListener('change', () => {
                const theme = resolve();
                document.documentElement.setAttribute('data-bs-theme', theme);
                dash_clientside.set_props('%s', {data: theme});
            });
        }
        const theme = resolve();
        document.documentElement.setAttribute('data-bs-theme', theme);
        return theme;
    }
    """ % THEME,
    Output(THEME, "data"),
    Input(CHOICE, "data"),
)

clientside_callback(
    """
    function () {
        const triggered = dash_clientside.callback_context.triggered;
        const id = triggered.length ? triggered[0].prop_id.split('.')[0] : null;
        return %s[id] || dash_clientside.no_update;
    }
    """ % {item_id: value for item_id, (_, value) in ITEMS.items()},
    Output(CHOICE, "data"),
    *(Input(item_id, "n_clicks") for item_id in ITEMS),
    prevent_initial_call=True,
)

# The menu marks the choice in use
clientside_callback(
    """
    function (choice) {
        const current = choice || 'system';
        return %s.map(value => value === current);
    }
    """ % [value for _, value in ITEMS.values()],
    *(Output(item_id, "active") for item_id in ITEMS),
    Input(CHOICE, "data"),
)
