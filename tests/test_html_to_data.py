"""测试 HTML 表格解析"""

import pytest
from petro_translator.table.html_to_data import parse_html_table


def test_simple_table():
    html = """
    <table>
        <tr><th>Parameter</th><th>Value</th><th>Unit</th></tr>
        <tr><td>Porosity</td><td>0.15</td><td>fraction</td></tr>
        <tr><td>Permeability</td><td>100</td><td>mD</td></tr>
    </table>
    """
    data = parse_html_table(html)
    assert len(data) == 3
    assert data[0] == ["Parameter", "Value", "Unit"]
    assert data[1] == ["Porosity", "0.15", "fraction"]
    assert data[2] == ["Permeability", "100", "mD"]


def test_colspan():
    html = """
    <table>
        <tr><th colspan="2">Header</th></tr>
        <tr><td>A</td><td>B</td></tr>
    </table>
    """
    data = parse_html_table(html)
    assert len(data) == 2
    assert data[0] == ["Header", "Header"]
    assert data[1] == ["A", "B"]


def test_rowspan():
    html = """
    <table>
        <tr><td rowspan="2">X</td><td>A</td></tr>
        <tr><td>B</td></tr>
    </table>
    """
    data = parse_html_table(html)
    assert len(data) == 2
    assert data[0] == ["X", "A"]
    assert data[1] == ["X", "B"]


def test_empty_cells():
    html = """
    <table>
        <tr><td></td><td>A</td></tr>
        <tr><td>B</td><td></td></tr>
    </table>
    """
    data = parse_html_table(html)
    assert data[0] == ["", "A"]
    assert data[1] == ["B", ""]


def test_no_table_raises():
    with pytest.raises(ValueError, match="No <table>"):
        parse_html_table("<div>not a table</div>")


def test_empty_table():
    html = "<table></table>"
    data = parse_html_table(html)
    assert data == []
