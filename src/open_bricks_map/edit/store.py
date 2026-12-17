"""Apply edits to the PostGIS editing database (Lakebase on Databricks).

Use a psycopg 3 connection opened with ``autocommit=True``; each call manages its own transaction.
An upload is all or nothing: any validation error or version conflict rolls the whole thing back.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from open_bricks_map.edit.model import (
    MEMBER_CODES,
    Change,
    ElementType,
    Member,
    Node,
    Relation,
    Way,
    validate,
)

S = "obm_edit"
_CODE_TO_TYPE: dict[str, ElementType] = {v: k for k, v in MEMBER_CODES.items()}


class EditError(Exception):
    """Base class for editing errors (maps to an HTTP status in the API)."""

    status = 400


class ValidationFailed(EditError):
    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


class NotFound(EditError):
    status = 404


class Conflict(EditError):
    """Someone else changed the element, or it is deleted or still in use."""

    status = 409


class ChangesetClosed(Conflict):
    pass


@dataclass(frozen=True)
class DiffEntry:
    """What happened to one element of an upload (like an OSM ``diffResult``)."""

    type: ElementType
    old_id: int
    new_id: int | None
    new_version: int | None


class EditStore:
    def __init__(self, conn: Any) -> None:
        self.conn = conn

    # -- changesets -------------------------------------------------------------------------------

    def open_changeset(
        self,
        user: str,
        comment: str = "",
        source: str = "",
        tags: dict[str, str] | None = None,
    ) -> int:
        if not user:
            raise ValidationFailed(["a changeset needs an author"])
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO {S}.changesets (created_by, comment, source, tags)"
                " VALUES (%s, %s, %s, %s) RETURNING id",
                (user, comment, source, json.dumps(tags or {})),
            )
            return cur.fetchone()[0]

    def close_changeset(self, changeset_id: int, user: str) -> None:
        with self.conn.transaction(), self.conn.cursor() as cur:
            self._lock_changeset(cur, changeset_id, user)
            cur.execute(
                f"UPDATE {S}.changesets SET closed_at = now() WHERE id = %s", (changeset_id,)
            )

    def _lock_changeset(self, cur: Any, changeset_id: int, user: str) -> None:
        cur.execute(
            f"SELECT created_by, closed_at FROM {S}.changesets WHERE id = %s FOR UPDATE",
            (changeset_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFound(f"changeset {changeset_id} not found")
        if row[0] != user:
            raise Conflict(f"changeset {changeset_id} belongs to someone else")
        if row[1] is not None:
            raise ChangesetClosed(f"changeset {changeset_id} is closed")

    # -- upload -----------------------------------------------------------------------------------

    def apply(self, changeset_id: int, user: str, changes: Sequence[Change]) -> list[DiffEntry]:
        """Apply an upload inside one transaction and return the id/version of each element."""
        errors = validate(changes)
        if errors:
            raise ValidationFailed(errors)
        with self.conn.transaction(), self.conn.cursor() as cur:
            self._lock_changeset(cur, changeset_id, user)
            run = _Upload(cur, changeset_id)
            diff = [run.apply(change) for change in changes]
            run.refresh_ways()
            run.finish(len(changes))
        return diff

    # -- reads ------------------------------------------------------------------------------------

    def get(self, kind: ElementType, element_id: int) -> Node | Way | Relation:
        with self.conn.cursor() as cur:
            if kind == "node":
                cur.execute(
                    f"SELECT version, visible, ST_Y(geom), ST_X(geom), tags FROM {S}.nodes"
                    " WHERE id = %s",
                    (element_id,),
                )
                row = _visible(cur.fetchone(), kind, element_id)
                return Node(element_id, lat=row[2], lon=row[3], tags=row[4], version=row[0])
            if kind == "way":
                cur.execute(
                    f"SELECT version, visible, tags, ARRAY(SELECT node_id FROM {S}.way_nodes"
                    " WHERE way_id = w.id ORDER BY seq) FROM " + S + ".ways w WHERE id = %s",
                    (element_id,),
                )
                row = _visible(cur.fetchone(), kind, element_id)
                return Way(element_id, node_ids=tuple(row[3]), tags=row[2], version=row[0])
            cur.execute(
                f"SELECT version, visible, tags FROM {S}.relations WHERE id = %s", (element_id,)
            )
            row = _visible(cur.fetchone(), kind, element_id)
            cur.execute(
                f"SELECT member_type, member_id, role FROM {S}.relation_members"
                " WHERE relation_id = %s ORDER BY seq",
                (element_id,),
            )
            members = tuple(Member(_CODE_TO_TYPE[t], ref, role) for t, ref, role in cur.fetchall())
            return Relation(element_id, members=members, tags=row[2], version=row[0])

    def geometry_wkt(self, kind: ElementType, element_id: int) -> str | None:
        """Current geometry of a node or way as WKT (relations have none yet)."""
        table = {"node": "nodes", "way": "ways"}[kind]
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT ST_AsText(geom) FROM {S}.{table} WHERE id = %s", (element_id,))
            row = cur.fetchone()
        return row[0] if row else None

    def history(self, kind: ElementType, element_id: int) -> list[tuple[int, bool, int]]:
        """``(version, visible, changeset_id)`` of every version, oldest first."""
        with self.conn.cursor() as cur:
            cur.execute(
                f"SELECT version, visible, changeset_id FROM {S}.{kind}_history"
                " WHERE id = %s ORDER BY version",
                (element_id,),
            )
            return [tuple(r) for r in cur.fetchall()]


def _visible(row: Any, kind: str, element_id: int) -> Any:
    if row is None or not row[1]:
        raise NotFound(f"{kind} {element_id} not found")
    return row


class _Upload:
    """State of one upload: placeholder ids, touched elements, changeset bbox."""

    def __init__(self, cur: Any, changeset_id: int) -> None:
        self.cur = cur
        self.cs = changeset_id
        self.ids: dict[tuple[ElementType, int], int] = {}
        self.moved_nodes: set[int] = set()
        self.touched_ways: set[int] = set()

    def real(self, kind: ElementType, ref: int) -> int:
        return self.ids.get((kind, ref), ref) if ref < 0 else ref

    def apply(self, change: Change) -> DiffEntry:
        el = change.element
        handler = getattr(self, f"_{change.action}_{el.type}")
        new_id, version = handler(el)
        if change.action == "create":
            self.ids[(el.type, el.id)] = new_id
        if change.action == "delete":
            return DiffEntry(el.type, el.id, None, None)
        return DiffEntry(el.type, el.id, new_id, version)

    # -- shared -----------------------------------------------------------------------------------

    def _check_version(self, kind: ElementType, el: Node | Way | Relation) -> int:
        self.cur.execute(
            f"SELECT version, visible FROM {S}.{kind}s WHERE id = %s FOR UPDATE", (el.id,)
        )
        row = self.cur.fetchone()
        if row is None:
            raise NotFound(f"{kind} {el.id} not found")
        version, visible = row
        if not visible:
            raise Conflict(f"{kind} {el.id} was already deleted")
        if version != el.version:
            raise Conflict(f"{kind} {el.id}: you edited version {el.version}, current is {version}")
        return version + 1

    def _require_visible(self, kind: ElementType, ids: Iterable[int], where: str) -> None:
        ids = sorted(set(ids))
        if not ids:
            return
        self.cur.execute(
            f"SELECT id FROM {S}.{kind}s WHERE id = ANY(%s) AND visible FOR SHARE", (ids,)
        )
        missing = set(ids) - {r[0] for r in self.cur.fetchall()}
        if missing:
            raise Conflict(f"{where}: {kind}(s) {sorted(missing)} do not exist or are deleted")

    def _not_member_of_relation(self, kind: ElementType, element_id: int) -> None:
        self.cur.execute(
            f"SELECT rm.relation_id FROM {S}.relation_members rm"
            f" JOIN {S}.relations r ON r.id = rm.relation_id AND r.visible"
            " WHERE rm.member_type = %s AND rm.member_id = %s LIMIT 1",
            (MEMBER_CODES[kind], element_id),
        )
        row = self.cur.fetchone()
        if row:
            raise Conflict(f"{kind} {element_id} is still used by relation {row[0]}")

    # -- nodes ------------------------------------------------------------------------------------

    def _write_node(self, node_id: int, version: int, el: Node, insert: bool) -> None:
        tags = json.dumps(el.tags)
        point = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)"
        if insert:
            self.cur.execute(
                f"INSERT INTO {S}.nodes (id, version, changeset_id, geom, tags)"
                f" VALUES (%s, %s, %s, {point}, %s)",
                (node_id, version, self.cs, el.lon, el.lat, tags),
            )
        else:
            self.cur.execute(
                f"UPDATE {S}.nodes SET version = %s, changeset_id = %s, geom = {point},"
                " tags = %s, updated_at = now() WHERE id = %s",
                (version, self.cs, el.lon, el.lat, tags, node_id),
            )
        self.cur.execute(
            f"INSERT INTO {S}.node_history (id, version, visible, changeset_id, geom, tags)"
            f" SELECT id, version, visible, changeset_id, geom, tags FROM {S}.nodes WHERE id = %s",
            (node_id,),
        )

    def _create_node(self, el: Node) -> tuple[int, int]:
        self.cur.execute(f"SELECT nextval('{S}.node_id_seq')")
        node_id = self.cur.fetchone()[0]
        self._write_node(node_id, 1, el, insert=True)
        return node_id, 1

    def _modify_node(self, el: Node) -> tuple[int, int]:
        version = self._check_version("node", el)
        self._write_node(el.id, version, el, insert=False)
        self.moved_nodes.add(el.id)
        return el.id, version

    def _delete_node(self, el: Node) -> tuple[int, int]:
        version = self._check_version("node", el)
        self.cur.execute(f"SELECT way_id FROM {S}.way_nodes WHERE node_id = %s LIMIT 1", (el.id,))
        row = self.cur.fetchone()
        if row:
            raise Conflict(f"node {el.id} is still used by way {row[0]}")
        self._not_member_of_relation("node", el.id)
        self.cur.execute(
            f"UPDATE {S}.nodes SET version = %s, visible = false, changeset_id = %s, tags = '{{}}',"
            " updated_at = now() WHERE id = %s",
            (version, self.cs, el.id),
        )
        self.cur.execute(
            f"INSERT INTO {S}.node_history (id, version, visible, changeset_id, geom, tags)"
            f" SELECT id, version, visible, changeset_id, geom, tags FROM {S}.nodes WHERE id = %s",
            (el.id,),
        )
        return el.id, version

    # -- ways -------------------------------------------------------------------------------------

    def _write_way(self, way_id: int, version: int, el: Way, insert: bool) -> None:
        node_ids = [self.real("node", n) for n in el.node_ids]
        self._require_visible("node", node_ids, f"way {el.id}")
        tags = json.dumps(el.tags)
        if insert:
            self.cur.execute(
                f"INSERT INTO {S}.ways (id, version, changeset_id, tags, is_area)"
                " VALUES (%s, %s, %s, %s, %s)",
                (way_id, version, self.cs, tags, el.is_area),
            )
        else:
            self.cur.execute(
                f"UPDATE {S}.ways SET version = %s, changeset_id = %s, tags = %s, is_area = %s,"
                " updated_at = now() WHERE id = %s",
                (version, self.cs, tags, el.is_area, way_id),
            )
            self.cur.execute(f"DELETE FROM {S}.way_nodes WHERE way_id = %s", (way_id,))
        self.cur.executemany(
            f"INSERT INTO {S}.way_nodes (way_id, seq, node_id) VALUES (%s, %s, %s)",
            [(way_id, seq, n) for seq, n in enumerate(node_ids)],
        )
        self._way_history(way_id, node_ids)
        self.touched_ways.add(way_id)

    def _way_history(self, way_id: int, node_ids: list[int]) -> None:
        self.cur.execute(
            f"INSERT INTO {S}.way_history (id, version, visible, changeset_id, tags, node_ids)"
            f" SELECT id, version, visible, changeset_id, tags, %s::bigint[] FROM {S}.ways"
            " WHERE id = %s",
            (node_ids, way_id),
        )

    def _create_way(self, el: Way) -> tuple[int, int]:
        self.cur.execute(f"SELECT nextval('{S}.way_id_seq')")
        way_id = self.cur.fetchone()[0]
        self._write_way(way_id, 1, el, insert=True)
        return way_id, 1

    def _modify_way(self, el: Way) -> tuple[int, int]:
        version = self._check_version("way", el)
        self._write_way(el.id, version, el, insert=False)
        return el.id, version

    def _delete_way(self, el: Way) -> tuple[int, int]:
        version = self._check_version("way", el)
        self._not_member_of_relation("way", el.id)
        self.cur.execute(f"DELETE FROM {S}.way_nodes WHERE way_id = %s", (el.id,))
        self.cur.execute(
            f"UPDATE {S}.ways SET version = %s, visible = false, changeset_id = %s, tags = '{{}}',"
            " geom = NULL, updated_at = now() WHERE id = %s",
            (version, self.cs, el.id),
        )
        self._way_history(el.id, [])
        return el.id, version

    # -- relations --------------------------------------------------------------------------------

    def _write_relation(self, rel_id: int, version: int, el: Relation, insert: bool) -> None:
        members = [(m.type, self.real(m.type, m.ref), m.role) for m in el.members]
        for kind in ("node", "way", "relation"):
            self._require_visible(
                kind, [ref for t, ref, _ in members if t == kind], f"relation {el.id}"
            )
        tags = json.dumps(el.tags)
        if insert:
            self.cur.execute(
                f"INSERT INTO {S}.relations (id, version, changeset_id, tags)"
                " VALUES (%s, %s, %s, %s)",
                (rel_id, version, self.cs, tags),
            )
        else:
            self.cur.execute(
                f"UPDATE {S}.relations SET version = %s, changeset_id = %s, tags = %s,"
                " updated_at = now() WHERE id = %s",
                (version, self.cs, tags, rel_id),
            )
            self.cur.execute(f"DELETE FROM {S}.relation_members WHERE relation_id = %s", (rel_id,))
        self.cur.executemany(
            f"INSERT INTO {S}.relation_members (relation_id, seq, member_type, member_id, role)"
            " VALUES (%s, %s, %s, %s, %s)",
            [
                (rel_id, seq, MEMBER_CODES[t], ref, role)
                for seq, (t, ref, role) in enumerate(members)
            ],
        )
        self._relation_history(rel_id, members)

    def _relation_history(self, rel_id: int, members: list[tuple[str, int, str]]) -> None:
        payload = json.dumps([{"type": t, "ref": ref, "role": role} for t, ref, role in members])
        self.cur.execute(
            f"INSERT INTO {S}.relation_history (id, version, visible, changeset_id, tags, members)"
            f" SELECT id, version, visible, changeset_id, tags, %s FROM {S}.relations"
            " WHERE id = %s",
            (payload, rel_id),
        )

    def _create_relation(self, el: Relation) -> tuple[int, int]:
        self.cur.execute(f"SELECT nextval('{S}.relation_id_seq')")
        rel_id = self.cur.fetchone()[0]
        self._write_relation(rel_id, 1, el, insert=True)
        return rel_id, 1

    def _modify_relation(self, el: Relation) -> tuple[int, int]:
        version = self._check_version("relation", el)
        self._write_relation(el.id, version, el, insert=False)
        return el.id, version

    def _delete_relation(self, el: Relation) -> tuple[int, int]:
        version = self._check_version("relation", el)
        self._not_member_of_relation("relation", el.id)
        self.cur.execute(f"DELETE FROM {S}.relation_members WHERE relation_id = %s", (el.id,))
        self.cur.execute(
            f"UPDATE {S}.relations SET version = %s, visible = false, changeset_id = %s,"
            " tags = '{}', updated_at = now() WHERE id = %s",
            (version, self.cs, el.id),
        )
        self._relation_history(el.id, [])
        return el.id, version

    # -- end of upload ----------------------------------------------------------------------------

    def refresh_ways(self) -> None:
        """Rebuild the geometry of changed ways and of ways whose nodes moved; reject bad areas."""
        if self.moved_nodes:
            self.cur.execute(
                f"SELECT DISTINCT way_id FROM {S}.way_nodes WHERE node_id = ANY(%s)",
                (sorted(self.moved_nodes),),
            )
            self.touched_ways.update(r[0] for r in self.cur.fetchall())
        if not self.touched_ways:
            return
        ids = sorted(self.touched_ways)
        self.cur.execute(
            f"UPDATE {S}.ways SET geom = {S}.way_geometry(id, is_area)"
            " WHERE id = ANY(%s) AND visible",
            (ids,),
        )
        self.cur.execute(
            f"SELECT id, ST_IsValidReason(geom) FROM {S}.ways"
            " WHERE id = ANY(%s) AND visible AND is_area AND NOT ST_IsValid(geom)",
            (ids,),
        )
        invalid = self.cur.fetchall()
        if invalid:
            raise ValidationFailed([f"way {wid}: invalid polygon ({why})" for wid, why in invalid])

    def finish(self, num_changes: int) -> None:
        self.cur.execute(
            f"""
            WITH g AS (
                SELECT geom FROM {S}.node_history WHERE changeset_id = %(cs)s
                UNION ALL
                SELECT geom FROM {S}.ways WHERE changeset_id = %(cs)s AND geom IS NOT NULL
            )
            UPDATE {S}.changesets c
            SET num_changes = c.num_changes + %(n)s,
                bbox = (SELECT ST_Envelope(ST_Collect(geom)) FROM g)
            WHERE c.id = %(cs)s
            """,
            {"cs": self.cs, "n": num_changes},
        )
