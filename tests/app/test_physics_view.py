"""What the Physics tab shows and copies (issue 18), without Qt."""

import numpy as np

from rigidforge.app.document import Document
from rigidforge.app.physics_view import Group, Row, copy_all_text, physics_groups
from rigidforge.core.model import Link
from rigidforge.physics.inertia import MassProperties
from rigidforge.physics.live import ModelMass
from rigidforge.physics.mass import LinkMassProperties


def test_rows_text_and_copy_text() -> None:
    com = Row("link.com", "CoM x, y, z (mm)", ("1.000", "-2.500", "0.000"))
    assert com.text == "1.000, -2.500, 0.000" and com.copy_text == "1.000\t-2.500\t0.000"
    principal = Row("p", "Principal (g·mm²)", ("1.000", "2.000", "3.000"), separator="\n")
    assert principal.text == "1.000\n2.000\n3.000" and principal.copy_text == "1.000\t2.000\t3.000"
    text = copy_all_text(
        [
            Group("Model", (Row("model.mass", "Total mass (g)", ("10.000",)),)),
            Group("Link a", (com,)),
        ]
    )
    assert text == (
        "Model\nTotal mass (g)\t10.000\n\nLink a\nCoM x, y, z (mm)\t1.000\t-2.500\t0.000\n"
    )
    assert copy_all_text([]) == ""


def test_groups_follow_the_selection() -> None:
    doc = Document()
    link = Link(name="coxa")
    doc.model.links.append(link)
    assert [g.title for g in physics_groups(doc, ModelMass(), [])] == ["Model"]
    props = MassProperties(0.02, np.array([0.001, 0.0, -0.002]), np.diag([1e-6, 2e-6, 3e-6]))
    mass = ModelMass(links={link.id: LinkMassProperties(link.id, props, ())})
    model, coxa = physics_groups(doc, mass, [link.id])
    assert coxa.title == "Link coxa (link frame)"
    rows = {r.key: r for r in coxa.rows}
    assert rows["link.mass"].text == "20.000"
    assert rows["link.com"].copy_text == "1.000\t0.000\t-2.000"
    assert rows["link.ixx"].text == "1000.000" and rows["link.ixy"].text == "0.000"
    assert rows["link.principal"].copy_text == "1000.000\t2000.000\t3000.000"
    assert rows["link.source"].text == "0 parts"
    assert model.rows[0].text == "20.000"
    assert physics_groups(Document(), mass, []) == []  # an empty project: the empty state
