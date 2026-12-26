-- OPEN BRICKS MAP editing database (PostgreSQL + PostGIS; Lakebase on Databricks).
-- Model of the OpenStreetMap API 0.6: nodes, ways, relations, changesets and full history.
-- Current tables hold the latest version of each element; *_history tables hold every version.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS obm_edit;

-- New elements get ids from 10^15 up, far from OpenStreetMap ids (imported elements keep theirs).
CREATE SEQUENCE IF NOT EXISTS obm_edit.node_id_seq START WITH 1000000000000000;
CREATE SEQUENCE IF NOT EXISTS obm_edit.way_id_seq START WITH 1000000000000000;
CREATE SEQUENCE IF NOT EXISTS obm_edit.relation_id_seq START WITH 1000000000000000;

CREATE TABLE obm_edit.changesets (
    id           bigserial PRIMARY KEY,
    created_by   text        NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    closed_at    timestamptz,
    comment      text        NOT NULL DEFAULT '',
    source       text        NOT NULL DEFAULT '',
    tags         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    num_changes  integer     NOT NULL DEFAULT 0,
    bbox         geometry(Geometry, 4326)
);
COMMENT ON TABLE obm_edit.changesets IS 'Group of edits by one person, with comment and source (as in OSM).';
CREATE INDEX changesets_created_by_idx ON obm_edit.changesets (created_by, created_at DESC);
CREATE INDEX changesets_bbox_idx ON obm_edit.changesets USING gist (bbox);

-- Current state ---------------------------------------------------------------------------------

CREATE TABLE obm_edit.nodes (
    id            bigint      PRIMARY KEY,
    version       integer     NOT NULL CHECK (version >= 1),
    visible       boolean     NOT NULL DEFAULT true,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    geom          geometry(Point, 4326) NOT NULL,
    tags          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX nodes_geom_idx ON obm_edit.nodes USING gist (geom) WHERE visible;
CREATE INDEX nodes_tags_idx ON obm_edit.nodes USING gin (tags);

CREATE TABLE obm_edit.ways (
    id            bigint      PRIMARY KEY,
    version       integer     NOT NULL CHECK (version >= 1),
    visible       boolean     NOT NULL DEFAULT true,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    tags          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    is_area       boolean     NOT NULL DEFAULT false,
    geom          geometry(Geometry, 4326),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON COLUMN obm_edit.ways.geom IS 'Derived from the nodes: LineString, or Polygon when is_area.';
CREATE INDEX ways_geom_idx ON obm_edit.ways USING gist (geom) WHERE visible;
CREATE INDEX ways_tags_idx ON obm_edit.ways USING gin (tags);

CREATE TABLE obm_edit.way_nodes (
    way_id   bigint  NOT NULL REFERENCES obm_edit.ways (id) ON DELETE CASCADE,
    seq      integer NOT NULL,
    node_id  bigint  NOT NULL REFERENCES obm_edit.nodes (id),
    PRIMARY KEY (way_id, seq)
);
CREATE INDEX way_nodes_node_idx ON obm_edit.way_nodes (node_id);

CREATE TABLE obm_edit.relations (
    id            bigint      PRIMARY KEY,
    version       integer     NOT NULL CHECK (version >= 1),
    visible       boolean     NOT NULL DEFAULT true,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    tags          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX relations_tags_idx ON obm_edit.relations USING gin (tags);

CREATE TABLE obm_edit.relation_members (
    relation_id  bigint  NOT NULL REFERENCES obm_edit.relations (id) ON DELETE CASCADE,
    seq          integer NOT NULL,
    member_type  char(1) NOT NULL CHECK (member_type IN ('n', 'w', 'r')),
    member_id    bigint  NOT NULL,
    role         text    NOT NULL DEFAULT '',
    PRIMARY KEY (relation_id, seq)
);
CREATE INDEX relation_members_member_idx ON obm_edit.relation_members (member_type, member_id);

-- History (every version, including deletions) ---------------------------------------------------

CREATE TABLE obm_edit.node_history (
    id            bigint      NOT NULL,
    version       integer     NOT NULL,
    visible       boolean     NOT NULL,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    geom          geometry(Point, 4326) NOT NULL,
    tags          jsonb       NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

CREATE TABLE obm_edit.way_history (
    id            bigint      NOT NULL,
    version       integer     NOT NULL,
    visible       boolean     NOT NULL,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    tags          jsonb       NOT NULL,
    node_ids      bigint[]    NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

CREATE TABLE obm_edit.relation_history (
    id            bigint      NOT NULL,
    version       integer     NOT NULL,
    visible       boolean     NOT NULL,
    changeset_id  bigint      NOT NULL REFERENCES obm_edit.changesets (id),
    tags          jsonb       NOT NULL,
    members       jsonb       NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

-- Geometry of a way from its nodes ---------------------------------------------------------------

CREATE OR REPLACE FUNCTION obm_edit.way_geometry(p_way_id bigint, p_is_area boolean)
RETURNS geometry
LANGUAGE sql STABLE AS $$
    WITH pts AS (
        SELECT n.geom, wn.seq
        FROM obm_edit.way_nodes wn
        JOIN obm_edit.nodes n ON n.id = wn.node_id
        WHERE wn.way_id = p_way_id
    ),
    line AS (SELECT ST_MakeLine(geom ORDER BY seq) AS g, count(*) AS n FROM pts)
    SELECT CASE
        WHEN n < 2 THEN NULL
        WHEN p_is_area AND n >= 4 AND ST_IsClosed(g) THEN ST_MakePolygon(g)
        ELSE g
    END
    FROM line
$$;
