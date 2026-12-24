"""
Helpers for the tests: call Dash callbacks the way the browser does, and
build statements to upload. Every statement here is made up.
"""
import base64
import json

import fitz
import numpy as np
import pandas as pd


# ---------- Calling the app ----------

def id_key(component_id):
    """A component id as Dash writes it in callback specs: a dict id becomes sorted, compact JSON."""
    if isinstance(component_id, dict):
        return json.dumps(component_id, sort_keys=True, separators=(",", ":"))
    return component_id


def id_value(component_id):
    """A component id as the browser sends it: a dict id as a dict."""
    if isinstance(component_id, str) and component_id.startswith("{"):
        return json.loads(component_id)
    return component_id


def split_outputs(output):
    """'..a.x...b.y..' -> [{'id': 'a', 'property': 'x'}, {'id': 'b', 'property': 'y'}]."""
    parts = output[2:-2].split("...") if output.startswith("..") else [output]
    specs = []
    for part in parts:
        component_id, prop = part.rsplit(".", 1)
        specs.append({"id": id_value(component_id), "property": prop})
    return specs


def is_pattern(spec_id):
    """Whether an id from the callback specs is a pattern, like {"type": "x", "txn": ["ALL"]}."""
    return spec_id.startswith("{") and any(isinstance(v, list) for v in json.loads(spec_id).values())


def fits(pattern, component_id):
    """Whether a dict id is one of those a pattern id stands for."""
    return set(pattern) == set(component_id) and all(
        isinstance(v, list) or component_id[k] == v for k, v in pattern.items())


def _has_input(cb, trigger, by_pattern):
    """Whether a callback has the trigger as an input: its exact id, or with by_pattern, a pattern standing for it."""
    component_id, prop = trigger
    for spec in cb["inputs"]:
        if spec["property"] != prop:
            continue
        if by_pattern:
            if isinstance(component_id, dict) and is_pattern(spec["id"]) and fits(json.loads(spec["id"]), component_id):
                return True
        elif spec["id"] == id_key(component_id):
            return True
    return False


class DashClient:
    """The app's callbacks, called through Flask's test client."""

    def __init__(self, flask_client):
        self.http = flask_client
        assert self.http.get("/").status_code == 200  # the first request finishes Dash's setup
        self.callbacks = self.http.get("/_dash-dependencies").get_json()

    def find(self, trigger=None, output=None):
        """
        The one callback that has `trigger`, an (id, property) pair, as an
        input, and `output` in its outputs, when given. A dict id that no
        callback has as such finds the callback whose pattern input stands for it.
        """
        matches = [cb for cb in self.callbacks if output is None or output in cb["output"]]
        if trigger is not None:
            exact = [cb for cb in matches if _has_input(cb, trigger, by_pattern=False)]
            matches = exact or [cb for cb in matches if _has_input(cb, trigger, by_pattern=True)]
        assert len(matches) == 1, f"{len(matches)} callbacks match trigger={trigger}, output={output}"
        return matches[0]

    def call(self, trigger, values=None, output=None, status=200):
        """
        Run the callback that `trigger` sets off, as if trigger's value just changed.

        Args:
            trigger: The (component id, property) that changed.
            values: {(component id, property): value} for the callback's inputs
                and states, the trigger's own value included. Missing ones are None.
                Write a dict id as id_key(id), since a dict can't be part of a key.
                A pattern input or state (ALL) gets every dict id here that it
                stands for, and an empty list if there's none.
            output: Part of an output, to pick between callbacks with the same trigger.
            status: The HTTP status expected: 200, or 204 when the callback declines.

        Returns:
            dict: {component id: {property: value}} from the response, or None for a 204.
        """
        cb = self.find(trigger, output)
        values = {(id_key(component_id), prop): v for (component_id, prop), v in (values or {}).items()}

        def arg(spec):
            if is_pattern(spec["id"]):
                pattern = json.loads(spec["id"])
                return [{"id": id_value(key), "property": prop, "value": v} for (key, prop), v in values.items()
                        if prop == spec["property"] and key.startswith("{") and fits(pattern, id_value(key))]
            return {"id": id_value(spec["id"]), "property": spec["property"],
                    "value": values.get((spec["id"], spec["property"]))}

        # A pattern output (ALL) stands for the dict ids in `values` that fit it
        outputs = []
        for spec in split_outputs(cb["output"]):
            if isinstance(spec["id"], dict) and any(isinstance(v, list) for v in spec["id"].values()):
                spec = [{"id": id_value(key), "property": prop} for (key, prop) in values
                        if prop == spec["property"] and key.startswith("{") and fits(spec["id"], id_value(key))]
            outputs.append(spec)
        body = {
            "output": cb["output"],
            "outputs": outputs if len(outputs) > 1 else outputs[0],
            "inputs": [arg(i) for i in cb["inputs"]],
            "state": [arg(s) for s in cb["state"]],
            "changedPropIds": [f"{id_key(trigger[0])}.{trigger[1]}"],
        }
        resp = self.http.post("/_dash-update-component", data=json.dumps(body), content_type="application/json")
        assert resp.status_code == status, resp.data[:2000]
        return resp.get_json()["response"] if resp.status_code == 200 else None

    def visit(self, path, search=""):
        """
        Render a page through Dash's page-routing callback, as a browser visit
        does. `search` is the query string, like "?view=review". Returns the page's layout.
        """
        cb = self.find(output="_pages_content.children")
        location = {"pathname": path, "href": f"http://localhost{path}{search}", "search": search, "hash": ""}
        values = {(i["id"], i["property"]): location.get(i["property"]) for i in cb["inputs"] + cb["state"]}
        first = cb["inputs"][0]
        response = self.call((first["id"], first["property"]), values, output="_pages_content.children")
        return response["_pages_content"]["children"]


def find_props(tree, component_id):
    """The props of the component with this id in a serialized layout, or None."""
    if isinstance(tree, dict):
        props = tree.get("props")
        if isinstance(props, dict) and props.get("id") == component_id:
            return props
        children = tree.values()
    elif isinstance(tree, list):
        children = tree
    else:
        return None
    for child in children:
        found = find_props(child, component_id)
        if found is not None:
            return found
    return None


def values(array):
    """Plotly 6 may send numbers as base64 typed arrays; return a plain list either way."""
    if isinstance(array, dict) and "bdata" in array:
        return np.frombuffer(base64.b64decode(array["bdata"]), dtype=array["dtype"]).tolist()
    return list(array)


def text_of(tree):
    """All the text in a serialized layout or value, for checking messages."""
    return json.dumps(tree)


def texts(tree):
    """The text in a serialized layout (or a component's props), one string per piece of text, in order."""
    if isinstance(tree, str):
        return [tree]
    if isinstance(tree, list):
        return [t for item in tree for t in texts(item)]
    if isinstance(tree, dict):
        return texts(tree.get("props", tree).get("children"))
    return []


# ---------- Statements to upload ----------

def data_url(raw, mime="text/csv"):
    """A file as dcc.Upload sends it."""
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def make_pdf(*pages):
    """A PDF with a page for each list of strings, each string on its own line, so its text comes back in order."""
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page(width=612, height=1600)
        y = 30
        for line in lines:
            page.insert_text((30, y), line, fontsize=9)
            y += 12
    raw = doc.tobytes()
    doc.close()
    return raw


BMO_CSV = (
    "Following data is valid as of 20251201101010 (Year/Month/Day/Hour/Minute/Second)\n"
    "\n"
    "Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description\n"
    "1,'5191230000001234',20251103,20251104,45.67,SAVE ON FOODS #2231 VANCOUVER BC\n"
    "2,'5191230000001234',20251105,20251106,-20.00,AMAZON.CA RETURN AMAZON.CA ON\n"
    "3,'5191230000001234',20251110,20251110,-500.00,PAYMENT RECEIVED - THANK YOU\n"
    "4,'5191230000001234',20251112,20251113,12.50,STARBUCKS 0123 VANCOUVER BC\n"
    "5,'5191230000001234',20251115,20251115,-25.00,CASHBACK REDEMPTION\n"
).encode()

BMO_CSV_EMPTY = (
    "Following data is valid as of 20251201101010 (Year/Month/Day/Hour/Minute/Second)\n"
    "\n"
    "Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description\n"
).encode()

# Laid out like Scotia online banking's export: a byte-order mark, the filter
# used on the first row, and card payments as "scotiabank transit" credits
SCOTIA_CSV = (
    "﻿Filter,Date,Description,Sub-description,Status,Type of Transaction,Amount\n"
    '"All available transactions (up to 2 years), From date=2025-01-01","2025-11-03","LOBLAWS 1234",'
    '"Vancouver Bc (Apple Pay)","posted","Debit","54.32"\n'
    '"","2025-11-04","UBER CANADA/UBERTRIP","Toronto On","posted","Debit","18.20"\n'
    '"","2025-11-16","SCOTIABANK TRANSIT","Vancouver Bc","posted","Credit","-310.00"\n'
    '"","2025-11-20","PAYMENT FROM - *****12*3456","","posted","Credit","-200.00"\n'
    '"","2025-11-22","AMAZON.CA REFUND","Amazon.ca On","posted","Credit","-15.00"\n'
).encode()

# Current BMO layout: subtotal 58.17 = 45.67 + 12.50
BMO_PDF_LINES = [
    "BMO CashBack Mastercard",
    "Statement period",
    "Nov. 3, 2025 - Dec. 2, 2025",
    "TRANS DATE POSTING DATE DESCRIPTION AMOUNT ($)",
    "Card number: XXXX XXXX XXXX 1234",
    "Nov. 3", "Nov. 4", "SAVE ON FOODS #2231 VANCOUVER BC", "45.67",
    "Nov. 5", "Nov. 6", "AMAZON.CA RETURN AMAZON.CA ON", "20.00 CR",
    "Nov. 10", "Nov. 10", "PAYMENT RECEIVED - THANK YOU", "500.00 CR",
    "Nov. 12", "Nov. 13", "STARBUCKS 0123 VANCOUVER BC", "12.50",
    "Subtotal for card number XXXX XXXX XXXX 1234",
    "$58.17",
]

# Layout up to early 2023, which prints "Grocery Bonus" and a reference number per line
BMO_OLD_PDF_LINES = [
    "BMO CashBack Mastercard",
    "Grocery Bonus",
    "PERIOD COVERED BY THIS STATEMENT",
    "Dec. 3, 2022 - Jan. 2, 2023",
    "Purchases and other charges",
    "+$58.17",
    "DATE DESCRIPTION REFERENCE NO. AMOUNT ($)",
    "Card Number: 5191 2300 0000 1234",
    "Dec. 5", "Dec. 6", "SAVE ON FOODS #2231 VANCOUVER BC", "1234567890123", "45.67",
    "Dec. 28", "Dec. 29", "STARBUCKS 0123 VANCOUVER BC", "1234567890124", "12.50",
    "Jan. 1", "Jan. 2", "PAYMENT RECEIVED - THANK YOU", "1234567890125", "500.00 CR",
    "Bonus reward(s) this statement",
]

SCOTIA_PDF_LINES = [
    "Scotiabank Scene+ Visa card",
    "Statement period Nov 3, 2025 - Dec 2, 2025",
    "REF.# TRANS. DATE POST DATE DETAILS AMOUNT($)",
    "001 Nov 3 Nov 4 LOBLAWS 1234 54.32",
]


def transactions(rows, file=0):
    """Read transactions, as repo.import_transactions takes them, from (date, amount, description, card[, category]) rows."""
    df = pd.DataFrame(
        [row if len(row) == 5 else (*row, None) for row in rows],
        columns=["Date", "Amount", "Description", "Card", "Category"],
    )
    df["Date"] = pd.to_datetime(df["Date"])
    df["File"] = file
    return df


def year_of_data(year):
    """Groceries $100 every month, and a single $1,200 trip in July: root.csv rows."""
    rows = [[f"{year}-{m:02d}-15", 100.0, "SAVE ON FOODS", "bmo_cashback", "Groceries", "Needs"] for m in range(1, 13)]
    rows.append([f"{year}-07-10", 1200.0, "AIR CANADA", "scotia_scene", "Travel", "Wants"])
    return rows


ROOT_COLUMNS = ["Date", "Amount", "Description", "Card", "Category", "Necessity"]


def write_root_csv(folder, rows):
    """An old-style root.csv in `folder`, to be moved into the database."""
    pd.DataFrame(rows, columns=ROOT_COLUMNS).to_csv(folder / "root.csv", index=False)
