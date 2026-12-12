"""Copy-on-Write Campaign World Overlay & explicit GM Bake-to-Template engine."""

from __future__ import annotations

from collections.abc import Sequence

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.world_gen.contracts import (
    CampaignWorldOverlay,
    WorldEdge,
    WorldNode,
    WorldTemplate,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="world_cow_overlay",
    spec_section="1.5.1",
    label="Immutable World Templates & Copy-on-Write Campaign Overlays",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("bake_world",),
        ui_panels=("OverlayDiffBadge",),
        schema_blocks=("WorldTemplate", "CampaignWorldOverlay"),
        studio_editors=("WorldAndDungeonCanvas",),
    ),
    scope="campaign",
    ai_dependency="none",
)


def _scrub_gm_fields_from_payload(world_dict: dict[str, object]) -> dict[str, object]:
    """Strip GM-only notes and secret clocks when producing a player-safe world payload."""
    scrubbed = dict(world_dict)
    raw_nodes = scrubbed.get("nodes")
    if isinstance(raw_nodes, dict):
        clean_nodes: dict[str, object] = {}
        for nid, nval in raw_nodes.items():
            if isinstance(nval, dict):
                copy_node = dict(nval)
                copy_node["gm_notes"] = ""
                clean_nodes[str(nid)] = copy_node
            else:
                clean_nodes[str(nid)] = nval
        scrubbed["nodes"] = clean_nodes

    raw_clocks = scrubbed.get("faction_clocks")
    if isinstance(raw_clocks, dict):
        clean_clocks = {
            str(cid): cval
            for cid, cval in raw_clocks.items()
            if not (isinstance(cval, dict) and cval.get("gm_only") is True)
        }
        scrubbed["faction_clocks"] = clean_clocks
    return scrubbed


class WorldOverlayEngine:
    """Manages Copy-on-Write campaign deltas without ever mutating Base World Templates."""

    def __init__(
        self,
        base_template: WorldTemplate,
        overlay: CampaignWorldOverlay | None = None,
        *,
        campaign_id: str = "campaign_default",
    ) -> None:
        self._base_template = base_template
        if overlay is None:
            self._overlay = CampaignWorldOverlay(
                campaign_id=campaign_id,
                base_world_id=base_template.world_id,
                base_world_hash=base_template.content_hash(),
            )
        else:
            self._overlay = overlay

    @property
    def base_template(self) -> WorldTemplate:
        """Return immutable base WorldTemplate."""
        return self._base_template

    @property
    def overlay(self) -> CampaignWorldOverlay:
        """Return current immutable CampaignWorldOverlay."""
        return self._overlay

    def resolve_node(self, node_id: str) -> WorldNode | None:
        """Resolve effective node applying overlay tombstones and overrides."""
        if node_id in self._overlay.deleted_node_ids:
            return None
        if node_id in self._overlay.node_overrides:
            return self._overlay.node_overrides[node_id]
        return self._base_template.nodes.get(node_id)

    def resolve_edge(self, edge_id: str) -> WorldEdge | None:
        """Resolve effective edge applying overlay tombstones and overrides."""
        if edge_id in self._overlay.deleted_edge_ids:
            return None
        if edge_id in self._overlay.edge_overrides:
            return self._overlay.edge_overrides[edge_id]
        return self._base_template.edges.get(edge_id)

    def upsert_node(self, node: WorldNode) -> CampaignWorldOverlay:
        """Write or edit a node strictly in the Campaign CoW Overlay."""
        overrides = dict(self._overlay.node_overrides)
        overrides[node.node_id] = node
        deleted = tuple(nid for nid in self._overlay.deleted_node_ids if nid != node.node_id)
        self._overlay = self._overlay.model_copy(
            update={
                "node_overrides": overrides,
                "deleted_node_ids": deleted,
                "overlay_version": self._overlay.overlay_version + 1,
            }
        )
        return self._overlay

    def delete_node(self, node_id: str) -> CampaignWorldOverlay:
        """Mark a node as deleted in the Campaign CoW Overlay without touching base_template."""
        overrides = dict(self._overlay.node_overrides)
        overrides.pop(node_id, None)
        deleted = tuple(sorted(set(self._overlay.deleted_node_ids) | {node_id}))
        self._overlay = self._overlay.model_copy(
            update={
                "node_overrides": overrides,
                "deleted_node_ids": deleted,
                "overlay_version": self._overlay.overlay_version + 1,
            }
        )
        return self._overlay

    def upsert_edge(self, edge: WorldEdge) -> CampaignWorldOverlay:
        """Write or edit an edge strictly in the Campaign CoW Overlay."""
        overrides = dict(self._overlay.edge_overrides)
        overrides[edge.edge_id] = edge
        deleted = tuple(eid for eid in self._overlay.deleted_edge_ids if eid != edge.edge_id)
        self._overlay = self._overlay.model_copy(
            update={
                "edge_overrides": overrides,
                "deleted_edge_ids": deleted,
                "overlay_version": self._overlay.overlay_version + 1,
            }
        )
        return self._overlay

    def delete_edge(self, edge_id: str) -> CampaignWorldOverlay:
        """Mark an edge deleted in the Campaign CoW Overlay."""
        overrides = dict(self._overlay.edge_overrides)
        overrides.pop(edge_id, None)
        deleted = tuple(sorted(set(self._overlay.deleted_edge_ids) | {edge_id}))
        self._overlay = self._overlay.model_copy(
            update={
                "edge_overrides": overrides,
                "deleted_edge_ids": deleted,
                "overlay_version": self._overlay.overlay_version + 1,
            }
        )
        return self._overlay

    def materialize_world(self) -> WorldTemplate:
        """Compute merged view of base_template + CampaignWorldOverlay deterministically."""
        nodes = {
            nid: node
            for nid, node in self._base_template.nodes.items()
            if nid not in self._overlay.deleted_node_ids
        }
        nodes.update(self._overlay.node_overrides)

        edges = {
            eid: edge
            for eid, edge in self._base_template.edges.items()
            if eid not in self._overlay.deleted_edge_ids
        }
        edges.update(self._overlay.edge_overrides)

        ambient = {k: list(v) for k, v in self._base_template.ambient_pools.items()}
        for room_id, entries in self._overlay.custom_ambient_entries.items():
            existing = ambient.setdefault(room_id, [])
            seen_ids = {e.entry_id for e in existing}
            for entry in entries:
                if entry.entry_id not in seen_ids:
                    existing.append(entry)
        frozen_ambient = {k: tuple(v) for k, v in sorted(ambient.items())}

        return self._base_template.model_copy(
            update={"nodes": nodes, "edges": edges, "ambient_pools": frozen_ambient}
        )

    def bake_to_base_template(
        self,
        *,
        node_ids: Sequence[str] | None = None,
        edge_ids: Sequence[str] | None = None,
        new_version: str | None = None,
    ) -> tuple[WorldTemplate, CampaignWorldOverlay]:
        """Explicitly promote selected (or all) overlay changes into a new WorldTemplate."""
        target_nodes = (
            set(node_ids)
            if node_ids is not None
            else (set(self._overlay.node_overrides) | set(self._overlay.deleted_node_ids))
        )
        target_edges = (
            set(edge_ids)
            if edge_ids is not None
            else (set(self._overlay.edge_overrides) | set(self._overlay.deleted_edge_ids))
        )

        next_nodes = dict(self._base_template.nodes)
        rem_node_overrides = dict(self._overlay.node_overrides)
        rem_deleted_nodes = list(self._overlay.deleted_node_ids)
        for nid in sorted(target_nodes):
            if nid in rem_deleted_nodes:
                next_nodes.pop(nid, None)
                rem_deleted_nodes.remove(nid)
            elif nid in rem_node_overrides:
                promoted = rem_node_overrides.pop(nid)
                next_nodes[nid] = promoted.model_copy(update={"provenance": "base_template"})

        next_edges = dict(self._base_template.edges)
        rem_edge_overrides = dict(self._overlay.edge_overrides)
        rem_deleted_edges = list(self._overlay.deleted_edge_ids)
        for eid in sorted(target_edges):
            if eid in rem_deleted_edges:
                next_edges.pop(eid, None)
                rem_deleted_edges.remove(eid)
            elif eid in rem_edge_overrides:
                promoted_edge = rem_edge_overrides.pop(eid)
                next_edges[eid] = promoted_edge.model_copy(update={"provenance": "base_template"})

        baked_world = self._base_template.model_copy(
            update={
                "version": new_version or self._base_template.version,
                "nodes": next_nodes,
                "edges": next_edges,
            }
        )
        next_overlay = self._overlay.model_copy(
            update={
                "base_world_hash": baked_world.content_hash(),
                "node_overrides": rem_node_overrides,
                "deleted_node_ids": tuple(rem_deleted_nodes),
                "edge_overrides": rem_edge_overrides,
                "deleted_edge_ids": tuple(rem_deleted_edges),
                "overlay_version": self._overlay.overlay_version + 1,
            }
        )
        self._base_template = baked_world
        self._overlay = next_overlay
        return baked_world, next_overlay

    def export_world_payload(
        self,
        *,
        include_overlay: bool = False,
        player_safe: bool = False,
    ) -> dict[str, object]:
        """Serialize base or overlay-merged WorldTemplate payload for `.rpgworld` archiving."""
        target_world = self.materialize_world() if include_overlay else self._base_template
        raw_payload = target_world.model_dump(mode="json")
        if player_safe:
            return _scrub_gm_fields_from_payload(raw_payload)
        return raw_payload
