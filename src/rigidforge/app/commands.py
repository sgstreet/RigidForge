"""The edit commands behind the Edit menu and the right-click menus (M2 task 6; headless
since task 27).

``EDIT_COMMANDS`` lists each command once: its id, menu label, shortcut and tooltip. A front
end builds its menus, buttons and key bindings from the list and calls ``EditCommands`` to
know what is enabled and to run a command, so the Qt GUI and any other front end behave the
same. Each command turns the current selection into one undoable ``Document.execute`` call
built on ``rigidforge.core.edits``. An edit the model refuses (``EditError``) is reported
through ``report`` and changes nothing.

Labels keep Qt's ``&`` mnemonic marks (``plain_label`` drops them). A shortcut is a key
sequence in Qt's portable text form (``"Ctrl+Shift+L"``) or, in ``standard_key``, the name
of a platform's standard key (``"Undo"``, ``"Redo"``, ``"Delete"``).
"""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from rigidforge.app.document import Document, ItemKind
from rigidforge.app.mating import existing_link_frame_origin, link_frame_origin
from rigidforge.app.selection import Selection
from rigidforge.core import edits
from rigidforge.core.duplicate import RenameRule, duplicate_links
from rigidforge.core.model import Link, RobotModel


@dataclass(frozen=True)
class CommandSpec:
    id: str
    """``EditCommands`` runs it as ``do_<id>`` and enables it from ``enabled()[id]``."""
    label: str
    shortcut: str | None = None
    standard_key: str | None = None
    tooltip: str = ""

    @property
    def object_name(self) -> str:
        return f"action_{self.id}"


def plain_label(label: str) -> str:
    """A label without its ``&`` mnemonic marks (``&&`` stays a literal ``&``)."""
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


EDIT_COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec("undo", "&Undo", standard_key="Undo"),
    CommandSpec("redo", "&Redo", standard_key="Redo"),
    CommandSpec("add_link", "Add &Link", "Ctrl+Shift+L"),
    CommandSpec("make_link", "&Make Link from Selection", "Ctrl+L"),
    CommandSpec("unassign", "&Unassign Parts", "Ctrl+U"),
    CommandSpec(
        "add_loop",
        "Add Loop &Constraint",
        "Ctrl+Alt+L",
        tooltip="Close a kinematic loop between the two selected joint origins (on different "
        "links); MJCF, SDF and USD keep it, URDF cannot",
    ),
    CommandSpec(
        "link_frame_origin",
        "Add Joint Origin at Lin&k Frame",
        "Ctrl+Alt+O",
        tooltip="A joint origin at each selected link's own frame, to joint an empty link "
        "from (one already there is kept)",
    ),
    CommandSpec("rename", "Re&name...", "F2"),
    CommandSpec("remove", "&Delete", standard_key="Delete"),
    CommandSpec(
        "duplicate",
        "D&uplicate...",
        "Ctrl+D",
        tooltip="Copy the selected links with their joints, joint origins and parts, renamed",
    ),
    CommandSpec(
        "group_links",
        "&Group Links",
        "Ctrl+G",
        tooltip="Put the selected links in a new link group, a folder in the tree "
        "(rename it with F2)",
    ),
    CommandSpec(
        "ungroup",
        "Ung&roup",
        "Ctrl+Shift+G",
        tooltip="Delete the selected link groups, keeping their links, or take the selected "
        "links out of their groups",
    ),
)
COMMANDS_BY_ID = {spec.id: spec for spec in EDIT_COMMANDS}
EDIT_MENU: tuple[str | None, ...] = (
    "undo",
    "redo",
    None,
    "add_link",
    "make_link",
    "unassign",
    "add_loop",
    "link_frame_origin",
    None,
    "duplicate",
    "group_links",
    "ungroup",
    "rename",
    "remove",
)
"""The Edit menu's order (``None``: a separator)."""


@dataclass(frozen=True)
class DuplicateRequest:
    """What the duplicate dialog returns: the links to copy and the rename rule."""

    links: tuple[UUID, ...]
    rule: RenameRule


def suggested_rule(names: list[str]) -> RenameRule:
    """A first guess: find the names' shared prefix up to its last ``_`` (``l1_`` in
    ``l1_coxa``, ``l1_femur``) and replace it with ``l1_copy_``, ready to be edited to
    ``r1_``; without one, add a ``_copy`` suffix."""
    shared = _common_prefix(names)
    cut = shared.rfind("_")
    if cut > 0:
        prefix = shared[: cut + 1]
        return RenameRule(find=prefix, replace=prefix[:-1] + "_copy_")
    return RenameRule(suffix="_copy")


def _common_prefix(names: list[str]) -> str:
    """The characters all ``names`` start with (empty for none)."""
    if not names:
        return ""
    first, last = min(names), max(names)
    n = 0
    while n < min(len(first), len(last)) and first[n] == last[n]:
        n += 1
    return first[:n]


ChooseDuplicate = Callable[[RobotModel, list[UUID]], DuplicateRequest | None]
AskName = Callable[[str], str | None]
"""Asked for a new name, given the old one; ``None`` cancels."""


class EditCommands:
    """Runs the edit commands on a document's selection.

    ``choose_duplicate`` asks which links to copy and how to rename them, and ``ask_name``
    asks for a new name (``None`` from either cancels). Front ends set them to their own
    dialogs; tests replace them.
    """

    def __init__(
        self,
        document: Document,
        selection: Selection,
        report: Callable[[str], None],
        choose_duplicate: ChooseDuplicate | None = None,
        ask_name: AskName | None = None,
    ) -> None:
        self.document = document
        self.selection = selection
        self.report = report
        self.choose_duplicate: ChooseDuplicate = choose_duplicate or (lambda _m, _l: None)
        self.ask_name: AskName = ask_name or (lambda _old: None)
        self.copy_matching_mass = True
        """Give parts put in a link the mass settings of their repeats (issue 15; the
        ``copy_matching_mass`` setting)."""

    # -- selection helpers ---------------------------------------------------------------

    def selected(self, kind: ItemKind, expand: bool = False) -> list[UUID]:
        """Selected items of one kind, in model order. With ``expand``, a selected link
        group stands for its links (task 26)."""
        doc = self.document
        m = doc.model
        origins = [o.id for link in m.links for o in link.joint_origins]
        ordered = [
            x.id for x in (*m.links, *m.joints, *m.parts, *m.link_groups, *m.loop_constraints)
        ]
        ordered += origins
        chosen = doc.expand_groups(self.selection.ids) if expand else self.selection.ids
        return [i for i in ordered if i in chosen and doc.kind_of(i) == kind]

    def grouped_links(self) -> list[UUID]:
        """Selected links that are in a link group."""
        model = self.document.model
        return [i for i in self.selected(ItemKind.LINK) if model.link_group_of(i) is not None]

    def enabled(self) -> dict[str, bool]:
        """Whether each command in ``EDIT_COMMANDS`` can run on the current selection."""
        parts = self.selected(ItemKind.PART)
        assigned = [p for p in parts if (part := self.document.part(p)) and part.link]
        stack = self.document.undo_stack
        return {
            "undo": stack.can_undo(),
            "redo": stack.can_redo(),
            "add_link": True,
            "make_link": bool(parts),
            "unassign": bool(assigned),
            "remove": bool(self.selection.ids),
            "rename": len(self.selection.ids) == 1,
            "duplicate": bool(self.selected(ItemKind.LINK, expand=True)),
            "group_links": bool(self.selected(ItemKind.LINK)),
            "ungroup": bool(self.selected(ItemKind.LINK_GROUP) or self.grouped_links()),
            "add_loop": self._loop_origins() is not None,
            "link_frame_origin": bool(self.selected(ItemKind.LINK)),
        }

    def _loop_origins(self) -> tuple[UUID, UUID] | None:
        """Two selected joint origins on different links, in a stable order, or ``None``."""
        origins = self.selected(ItemKind.JOINT_ORIGIN)
        if len(origins) != 2 or len(self.selection.ids) != 2:
            return None
        links: dict[UUID, UUID] = {}
        for origin in origins:
            found = self.document.joint_origin(origin)
            if found is None:
                return None
            links[origin] = found[0].id
        if len(set(links.values())) != 2:
            return None
        order = [link.id for link in self.document.model.links]
        first, second = sorted(origins, key=lambda o: order.index(links[o]))
        return first, second

    def _run[T](self, text: str, edit: Callable[[RobotModel], T]) -> T | None:
        try:
            return self.document.execute(text, edit)
        except edits.EditError as exc:
            self.report(f"{text}: {exc}")
            return None

    # -- commands ------------------------------------------------------------------------

    def do_undo(self) -> None:
        self.document.undo_stack.undo()

    def do_redo(self) -> None:
        self.document.undo_stack.redo()

    def do_add_loop(self) -> UUID | None:
        """Close a loop between the two selected joint origins (M3 task 8), then select it."""
        pair = self._loop_origins()
        if pair is None:
            self.report("Add loop constraint: select two joint origins on different links")
            return None
        made = self._run("Add loop constraint", lambda m: edits.add_loop_constraint(m, *pair))
        if made is None:
            return None
        self.selection.set({made.id})
        return made.id

    def do_link_frame_origin(self) -> list[UUID]:
        """A joint origin at each selected link's frame (issue 16), in one undo step; links
        that have one already keep it. Selects them all."""
        links = self.selected(ItemKind.LINK)
        if not links:
            return []
        model = self.document.model
        if all(existing_link_frame_origin(model, lk) is not None for lk in links):
            origins = [o for lk in links if (o := existing_link_frame_origin(model, lk))]
        else:
            made = self._run(
                "Add joint origin at link frame",
                lambda m: [link_frame_origin(m, lk) for lk in links],
            )
            if made is None:
                return []
            origins = made
        self.selection.set(set(origins))
        return origins

    def do_add_link(self) -> UUID | None:
        link = self._run("Add link", lambda m: edits.add_link(m))
        if link is not None:
            self.selection.set({link.id})
            return link.id
        return None

    def _files_of(self, part_ids: list[UUID], link_id: UUID | None = None) -> set[str]:
        """The source files (by content) of these parts, plus those already in ``link_id``."""
        doc = self.document
        parts = [p for i in part_ids if (p := doc.part(i)) is not None]
        if link_id is not None:
            parts += doc.parts_of_link(link_id)
        return {f"{p.source.sha256}:{p.source.asset}" for p in parts}

    def _refuse_mixed(self, what: str, files: set[str]) -> bool:
        """The GUI keeps one STEP file per link (decided 2026-11-23); scripts and the core
        model still allow mixing. Returns True (and reports) when the edit would mix."""
        if len(files) <= 1:
            return False
        self.report(
            f"{what}: the parts come from {len(files)} files, and a link holds the parts of one "
            "STEP file. Combine them in CAD into one file, or make one link per file."
        )
        return True

    def do_make_link(self) -> UUID | None:
        parts = self.selected(ItemKind.PART)
        if self._refuse_mixed("Make link", self._files_of(parts)):
            return None
        copied: list[UUID] = []

        def edit(model: RobotModel) -> Link:
            link = edits.make_link_from_parts(model, parts)
            copied[:] = self._copy_mass(model, parts)
            return link

        link = self._run("Make link from selection", edit)
        if link is not None:
            self._report_copied(copied)
            self.selection.set({link.id})
            return link.id
        return None

    def _copy_mass(self, model: RobotModel, parts: list[UUID]) -> list[UUID]:
        """Inside the same edit, so one undo takes back the link and the copied settings."""
        return edits.copy_matching_mass(model, parts) if self.copy_matching_mass else []

    def _report_copied(self, copied: list[UUID]) -> None:
        if copied:
            n = len(copied)
            self.report(
                f"Copied mass settings to {n} part{'s' * (n != 1)} from matching parts "
                "(turn this off in Edit > Settings > Modelling)"
            )

    def do_move_to_link(self, link_id: UUID) -> None:
        parts = self.selected(ItemKind.PART)
        name = self.document.display_name(link_id)
        if self._refuse_mixed(f"Move to {name}", self._files_of(parts, link_id)):
            return
        copied: list[UUID] = []

        def edit(model: RobotModel) -> None:
            edits.assign_parts(model, parts, link_id)
            copied[:] = self._copy_mass(model, parts)

        self._run(f"Move to {name}", edit)
        self._report_copied(copied)  # empty if the edit was refused

    def do_unassign(self) -> None:
        parts = self.selected(ItemKind.PART)
        self._run("Unassign parts", lambda m: edits.assign_parts(m, parts, None))

    def do_remove(self) -> None:
        joints = self.selected(ItemKind.JOINT)
        links = self.selected(ItemKind.LINK)
        parts = self.selected(ItemKind.PART)
        origins = self.selected(ItemKind.JOINT_ORIGIN)
        groups = self.selected(ItemKind.LINK_GROUP)  # their links stay
        loops = self.selected(ItemKind.LOOP_CONSTRAINT)
        if not (joints or links or parts or origins or groups or loops):
            return

        def edit(model: RobotModel) -> None:
            for loop in loops:
                edits.remove_loop_constraint(model, loop)
            for group in groups:
                edits.remove_link_group(model, group)
            for origin in origins:  # before their links, which would take them along
                edits.remove_joint_origin(model, origin)
            for joint in joints:
                edits.remove_joint(model, joint)
            for link in links:
                edits.remove_link(model, link)
            edits.remove_parts(model, parts)

        count = len(joints) + len(links) + len(parts) + len(origins) + len(groups) + len(loops)
        self._run(f"Delete {count} item{'s' if count != 1 else ''}", edit)

    def do_rename(self, new_name: str | None = None) -> None:
        if len(self.selection.ids) != 1:
            return
        (item_id,) = self.selection.ids
        old = self.document.display_name(item_id)
        if new_name is None:
            new_name = self.ask_name(old)
            if new_name is None:
                return
        new_name = new_name.strip()
        if new_name == old:
            return
        if self.document.kind_of(item_id) == ItemKind.JOINT_ORIGIN:
            self._run(f"Rename {old}", lambda m: edits.edit_joint_origin(m, item_id, name=new_name))
            return
        self._run(f"Rename {old}", lambda m: edits.set_fields(m, item_id, name=new_name))

    def do_duplicate(self) -> list[UUID]:
        """Copy the selected links (a selected link group stands for its links; optionally
        those below them too) as one undo step, then select the copies (a copied group
        rather than its links). Returns the new links."""
        links = self.selected(ItemKind.LINK, expand=True)
        if not links:
            return []
        request = self.choose_duplicate(self.document.model, links)
        if request is None:
            return []
        count = len(request.links)
        ids = self._run(
            f"Duplicate {count} link{'s' * (count != 1)}",
            lambda m: duplicate_links(m, request.links, request.rule),
        )
        if ids is None:
            return []
        copies = [ids[old] for old in request.links]
        model = self.document.model
        new_groups = {g.id for g in model.link_groups if g.id in set(ids.values())}
        in_new_group = {lid for g in model.link_groups if g.id in new_groups for lid in g.links}
        self.selection.set(new_groups | {c for c in copies if c not in in_new_group})
        return copies

    def do_group_links(self) -> UUID | None:
        """A new link group of the selected links, then select it."""
        links = self.selected(ItemKind.LINK)
        if not links:
            return None
        group = self._run("Group links", lambda m: edits.add_link_group(m, links))
        if group is None:
            return None
        self.selection.set({group.id})
        return group.id

    def do_move_to_group(self, group_id: UUID) -> None:
        links = self.selected(ItemKind.LINK)
        name = self.document.display_name(group_id)
        self._run(f"Move to {name}", lambda m: edits.move_to_link_group(m, links, group_id))

    def do_ungroup(self) -> None:
        """Delete the selected groups (keeping their links, which become the selection) and
        take the selected links out of their groups."""
        groups = self.selected(ItemKind.LINK_GROUP)
        links = self.grouped_links()
        if not (groups or links):
            return
        doc = self.document
        freed = doc.expand_groups(groups) | set(links)

        def edit(model: RobotModel) -> None:
            for group in groups:
                edits.remove_link_group(model, group)
            edits.move_to_link_group(model, links, None)

        self._run("Ungroup", edit)
        self.selection.set(freed & doc.all_ids())
