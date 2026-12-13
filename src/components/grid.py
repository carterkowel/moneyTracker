"""Pieces shared by the tables built with AG Grid (dash-ag-grid)."""
import dash_ag_grid as dag

from core.repo import GUESSED

# AG Grid formats cells in the browser; dash-ag-grid includes d3-format for this
MONEY = {"function": "params.value == null ? '' : d3.format('$,.2f')(params.value)"}

# Who set a category, in words
SOURCE_LABELS = {
    "manual": "You",
    "rule": "Your rule",
    "seed": "Keyword",
    "memory": "Past labels",
    "model": "Model",
    "legacy": "Old CSV",
}


def how_label(source, confidence):
    """Where a category came from, with how sure the categorizer was when it guessed: 'Model 74%'."""
    if not source:
        return ""
    label = SOURCE_LABELS.get(source, source)
    if source in GUESSED and confidence is not None and confidence == confidence:  # not NaN
        label += f" {confidence:.0%}"
    return label


def grid(component_id, rows, columns, height=None, **kwargs):
    """
    A table in the app's style. Rows need a string `id`.

    Args:
        height (str): A CSS height, so a long table scrolls; None to fit every row.
    """
    options = {"animateRows": False, "suppressCellFocus": False, "tooltipShowDelay": 300,
               "enableCellTextSelection": True, "ensureDomOrder": True}
    options.update(kwargs.pop("dashGridOptions", {}))
    if height is None:
        options["domLayout"] = "autoHeight"
    return dag.AgGrid(
        id=component_id,
        rowData=rows,
        columnDefs=columns,
        defaultColDef={"sortable": True, "resizable": True, "filter": True, "minWidth": 90},
        dashGridOptions=options,
        getRowId="params.data.id",
        className="mt-grid",
        style={"height": height} if height else {},
        **kwargs,
    )
