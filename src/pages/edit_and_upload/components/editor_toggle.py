from dash import html, dcc
import dash_bootstrap_components as dbc
import dash_daq as daq

def editor_toggle(disabled=False):
    return html.Div([
        html.Div([
            daq.ToggleSwitch(
                id="editor-toggle-btn",
                value=False,
                color="#1F3A5F",
                disabled=disabled,
            ),
            html.Div(
                "Viewing. Switch on to edit.",
                id="editor-toggle-label",
                className="text-secondary"
            ),
        ], className="d-flex align-items-center gap-2"),

        dcc.Store(id="editor-mode-flag", data=False),

        dbc.Modal(
            [
                dbc.ModalHeader(dbc.ModalTitle("Save changes?"), close_button=False),
                dbc.ModalBody("Save your edits to the table, or discard them."),
                dbc.ModalFooter([
                    dbc.Button(
                        "Discard",
                        id="discard-changes-btn",
                        color="secondary",
                        outline=True,
                        disabled=disabled
                    ),
                    dbc.Button(
                        "Save",
                        id="confirm-save-btn",
                        color="primary",
                        disabled=disabled
                    ),
                ])
            ],
            id="save-confirm-modal",
            is_open=False,
            # Only Save or Discard close it, so the table never stays editable with the switch off
            backdrop="static",
            keyboard=False
        )
    ], className="mt-3")
