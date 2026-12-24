from dash import html
import dash_bootstrap_components as dbc

# Bootstrap Icons, served with the app (assets/vendor)
footer_links = [
    {"icon": "bi bi-envelope", "label": "Email", "url": "mailto:kowelcarter@gmail.com"},
    {"icon": "bi bi-github", "label": "GitHub", "url": "https://github.com/carterkowel"},
    {"icon": "bi bi-linkedin", "label": "LinkedIn", "url": "https://www.linkedin.com/in/carter-kowel-60bb3b1a2/"}
]

footer = html.Footer(
    dbc.Container(
        [
            html.Hr(),
            html.Div(
                [
                    html.A(
                        html.I(className=f"{link['icon']} fs-5", **{"aria-hidden": "true"}),
                        href=link["url"],
                        target="_blank",
                        rel="noopener noreferrer",
                        title=link["label"],
                        className="me-4",
                        **{"aria-label": link["label"]},
                    )
                    for link in footer_links
                ],
                className="text-center py-3"
            )
        ]
    ),
    className="mt-footer"
)
