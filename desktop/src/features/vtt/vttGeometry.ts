import type {
  AoeStencilSpec,
  CoverGrade,
  FogCellState,
  MapAnnotation,
  OccluderWall,
  SpatialScaleConfig,
  TokenSpatialState,
  VttPerspective,
  VttSceneState,
} from "./vttTypes.ts";

const COVER_BONUS_BY_GRADE: Record<CoverGrade, number> = {
  none: 0,
  half: 2,
  three_quarters: 5,
  total: 99,
};

function roundPrecision(value: number, decimals = 4): number {
  const factor = 10 ** decimals;
  return Math.round(value * factor) / factor;
}

export function computeDistanceCells(
  scale: SpatialScaleConfig,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number {
  const dx = Math.abs(x2 - x1);
  const dy = Math.abs(y2 - y1);

  if (scale.topology === "gridless_euclidean") {
    return Math.hypot(dx, dy);
  }

  if (scale.topology === "hex_pointy" || scale.topology === "hex_flat") {
    const q1 = Math.round(x1);
    const r1 = Math.round(y1);
    const q2 = Math.round(x2);
    const r2 = Math.round(y2);
    const dq = q2 - q1;
    const dr = r2 - r1;
    return (Math.abs(dq) + Math.abs(dq + dr) + Math.abs(dr)) / 2;
  }

  if (scale.diagonalMetric === "manhattan") {
    return dx + dy;
  }
  if (scale.diagonalMetric === "euclidean") {
    return Math.hypot(dx, dy);
  }
  if (scale.diagonalMetric === "alternating_diagonal") {
    const shortLeg = Math.min(dx, dy);
    const longLeg = Math.max(dx, dy);
    return longLeg + Math.floor(shortLeg / 2);
  }
  return Math.max(dx, dy);
}

export function compute3dDistance(
  scale: SpatialScaleConfig,
  ax: number,
  ay: number,
  az: number,
  bx: number,
  by: number,
  bz: number,
): {
  horizontalCells: number;
  horizontalWorld: number;
  distance3dWorld: number;
  elevationDelta: number;
  hasHighGround: boolean;
  distanceUnit: string;
} {
  const horizontalCells = computeDistanceCells(scale, ax, ay, bx, by);
  const horizontalWorld = horizontalCells * scale.cellDistance;
  const elevationDelta = az - bz;
  const distance3dWorld = Math.hypot(horizontalWorld, elevationDelta);
  return {
    horizontalCells: roundPrecision(horizontalCells),
    horizontalWorld: roundPrecision(horizontalWorld),
    distance3dWorld: roundPrecision(distance3dWorld),
    elevationDelta: roundPrecision(elevationDelta),
    hasHighGround: az > bz,
    distanceUnit: scale.distanceUnit,
  };
}

export function calibrateScaleFromCaliper(
  scale: SpatialScaleConfig,
  p1: readonly [number, number],
  p2: readonly [number, number],
  knownWorldDistance: number,
  distanceUnit?: string,
): SpatialScaleConfig {
  if (!Number.isFinite(knownWorldDistance) || knownWorldDistance <= 0) {
    throw new Error("Known distance must be greater than 0.");
  }
  const cellSpan = computeDistanceCells(scale, p1[0], p1[1], p2[0], p2[1]);
  if (cellSpan <= 1e-6) {
    throw new Error("Select two distinct points for the 2-point caliper.");
  }
  const newCellDistance = knownWorldDistance / cellSpan;
  const trimmedUnit = distanceUnit?.trim();
  return {
    ...scale,
    cellDistance: roundPrecision(newCellDistance, 6),
    distanceUnit: trimmedUnit ? trimmedUnit : scale.distanceUnit,
  };
}

function orientation(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cx: number,
  cy: number,
): number {
  return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
}

function onSegment(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  px: number,
  py: number,
): boolean {
  const eps = 1e-9;
  return (
    Math.min(ax, bx) - eps <= px &&
    px <= Math.max(ax, bx) + eps &&
    Math.min(ay, by) - eps <= py &&
    py <= Math.max(ay, by) + eps
  );
}

export function segmentsIntersect2d(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cx: number,
  cy: number,
  dx: number,
  dy: number,
): boolean {
  const eps = 1e-9;
  const o1 = orientation(ax, ay, bx, by, cx, cy);
  const o2 = orientation(ax, ay, bx, by, dx, dy);
  const o3 = orientation(cx, cy, dx, dy, ax, ay);
  const o4 = orientation(cx, cy, dx, dy, bx, by);

  if (((o1 > eps && o2 < -eps) || (o1 < -eps && o2 > eps)) && ((o3 > eps && o4 < -eps) || (o3 < -eps && o4 > eps))) {
    return true;
  }
  if (Math.abs(o1) <= eps && onSegment(ax, ay, bx, by, cx, cy)) return true;
  if (Math.abs(o2) <= eps && onSegment(ax, ay, bx, by, dx, dy)) return true;
  if (Math.abs(o3) <= eps && onSegment(cx, cy, dx, dy, ax, ay)) return true;
  return Math.abs(o4) <= eps && onSegment(cx, cy, dx, dy, bx, by);
}

export function wallBlocksRay25d(
  wall: OccluderWall,
  x1: number,
  y1: number,
  z1: number,
  x2: number,
  y2: number,
  z2: number,
  forLight = false,
): boolean {
  if (wall.doorState === "open") return false;
  if (forLight) {
    if (!wall.lightBlock) return false;
  } else if (wall.sightBlock === "none") {
    return false;
  }

  if (!segmentsIntersect2d(x1, y1, x2, y2, wall.x1, wall.y1, wall.x2, wall.y2)) {
    return false;
  }

  if (Math.min(z1, z2) > wall.zTop || Math.max(z1, z2) < wall.zBottom) {
    return false;
  }

  const rayDx = x2 - x1;
  const rayDy = y2 - y1;
  const wallDx = wall.x2 - wall.x1;
  const wallDy = wall.y2 - wall.y1;
  const denom = rayDx * wallDy - rayDy * wallDx;
  if (Math.abs(denom) > 1e-9) {
    const rawT = ((wall.x1 - x1) * wallDy - (wall.y1 - y1) * wallDx) / denom;
    const t = Math.max(0, Math.min(1, rawT));
    const zAtHit = z1 + t * (z2 - z1);
    return wall.zBottom <= zAtHit && zAtHit <= wall.zTop;
  }
  return true;
}

export function hasLineOfSight(
  scene: Pick<VttSceneState, "walls">,
  x1: number,
  y1: number,
  z1: number,
  x2: number,
  y2: number,
  z2: number,
): boolean {
  return scene.walls.every((wall) => !wallBlocksRay25d(wall, x1, y1, z1, x2, y2, z2, false));
}

function pointIlluminated(scene: VttSceneState, x: number, y: number, z: number): boolean {
  for (const light of scene.lights) {
    if (!light.enabled) continue;
    const dist = computeDistanceCells(scene.scale, light.x, light.y, x, y);
    if (dist > Math.max(light.brightRadiusCells, light.dimRadiusCells)) continue;
    const blocked = scene.walls.some((w) =>
      wallBlocksRay25d(w, light.x, light.y, light.z, x, y, z, true),
    );
    if (!blocked) return true;
  }
  return false;
}

export function computeFogStates(
  scene: VttSceneState,
  observerIds: readonly string[],
): {
  gridStates: Record<string, FogCellState>;
  visibleCells: Set<string>;
  nextExplored: string[];
} {
  const visibleCells = new Set<string>();
  const hasActiveLights = scene.lights.some((light) => light.enabled);

  for (const obsId of observerIds) {
    const token = scene.tokens[obsId];
    if (!token) continue;
    const eyeZ = token.zElevation + token.height;
    const maxSight = Math.max(token.visionRangeCells, token.darkvisionRangeCells);

    for (let cy = 0; cy < scene.scale.heightCells; cy += 1) {
      for (let cx = 0; cx < scene.scale.widthCells; cx += 1) {
        const dist = computeDistanceCells(scene.scale, token.x, token.y, cx, cy);
        if (dist > maxSight) continue;
        const key = `${cx},${cy}`;
        const targetZ = (scene.cellElevations[key] ?? 0) + 2.5;
        if (!hasLineOfSight(scene, token.x, token.y, eyeZ, cx, cy, targetZ)) continue;

        if (
          dist <= token.darkvisionRangeCells ||
          !hasActiveLights ||
          (dist <= token.visionRangeCells && pointIlluminated(scene, cx, cy, targetZ))
        ) {
          visibleCells.add(key);
        }
      }
    }
  }

  const exploredSet = new Set(scene.exploredCells);
  for (const cell of visibleCells) {
    exploredSet.add(cell);
  }

  const gridStates: Record<string, FogCellState> = {};
  for (let cy = 0; cy < scene.scale.heightCells; cy += 1) {
    for (let cx = 0; cx < scene.scale.widthCells; cx += 1) {
      const key = `${cx},${cy}`;
      if (visibleCells.has(key)) {
        gridStates[key] = "visible";
      } else if (exploredSet.has(key)) {
        gridStates[key] = "explored_memory";
      } else {
        gridStates[key] = "unexplored";
      }
    }
  }

  return {
    gridStates,
    visibleCells,
    nextExplored: Array.from(exploredSet).sort(),
  };
}

export function evaluateCover(
  scene: VttSceneState,
  attackerId: string,
  targetId: string,
): {
  coverGrade: CoverGrade;
  coverBonus: number;
  blockedRays: number;
  totalRays: number;
} {
  const att = scene.tokens[attackerId];
  const tgt = scene.tokens[targetId];
  if (!att || !tgt) {
    throw new Error("Both attacker and target tokens must exist.");
  }

  const attEyeZ = att.zElevation + att.height;
  const tgtMidZ = tgt.zElevation + tgt.height * 0.5;
  const offsets: readonly [number, number][] = [
    [-0.35, -0.35],
    [0.35, -0.35],
    [-0.35, 0.35],
    [0.35, 0.35],
  ];

  let lowestBlocked = offsets.length;
  for (const [axOff, ayOff] of offsets) {
    let blocked = 0;
    for (const [txOff, tyOff] of offsets) {
      const clear = hasLineOfSight(
        scene,
        att.x + axOff,
        att.y + ayOff,
        attEyeZ,
        tgt.x + txOff,
        tgt.y + tyOff,
        tgtMidZ,
      );
      if (!clear) blocked += 1;
    }
    if (blocked < lowestBlocked) {
      lowestBlocked = blocked;
    }
  }

  let coverGrade: CoverGrade = "total";
  if (lowestBlocked === 0) coverGrade = "none";
  else if (lowestBlocked <= 2) coverGrade = "half";
  else if (lowestBlocked === 3) coverGrade = "three_quarters";

  return {
    coverGrade,
    coverBonus: COVER_BONUS_BY_GRADE[coverGrade],
    blockedRays: lowestBlocked,
    totalRays: offsets.length,
  };
}

function pointInStencil(
  scale: SpatialScaleConfig,
  stencil: AoeStencilSpec,
  tx: number,
  ty: number,
  tz: number,
  targetHeight: number,
): boolean {
  if (tz + targetHeight < stencil.originZ || tz > stencil.originZ + stencil.heightCells) {
    return false;
  }

  const dx = tx - stencil.originX;
  const dy = ty - stencil.originY;
  const dist = computeDistanceCells(scale, stencil.originX, stencil.originY, tx, ty);

  if (stencil.shape === "circle") {
    return dist <= stencil.radiusOrLengthCells + 1e-9;
  }

  if (stencil.shape === "ring") {
    return (
      stencil.innerRadiusCells - 1e-9 <= dist &&
      dist <= stencil.radiusOrLengthCells + 1e-9
    );
  }

  if (stencil.shape === "cube") {
    const half = stencil.radiusOrLengthCells / 2;
    return Math.abs(dx) <= half + 1e-9 && Math.abs(dy) <= half + 1e-9;
  }

  if (stencil.shape === "cone") {
    if (dist > stencil.radiusOrLengthCells + 1e-9) return false;
    if (dist <= 1e-6) return true;
    const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
    const wrapped = ((((angle - stencil.directionDeg + 180) % 360) + 360) % 360) - 180;
    return Math.abs(wrapped) <= stencil.apertureDeg / 2 + 1e-9;
  }

  // line
  const rad = (stencil.directionDeg * Math.PI) / 180;
  const along = dx * Math.cos(rad) + dy * Math.sin(rad);
  const perp = Math.abs(-dx * Math.sin(rad) + dy * Math.cos(rad));
  return (
    -1e-9 <= along &&
    along <= stencil.radiusOrLengthCells + 1e-9 &&
    perp <= stencil.widthCells / 2 + 1e-9
  );
}

export function evaluateAoeCellsAndTargets(
  scene: VttSceneState,
  stencil: AoeStencilSpec,
): {
  affectedCells: Set<string>;
  hitTokenIds: string[];
} {
  const affectedCells = new Set<string>();
  for (let cy = 0; cy < scene.scale.heightCells; cy += 1) {
    for (let cx = 0; cx < scene.scale.widthCells; cx += 1) {
      const key = `${cx},${cy}`;
      const cellZ = scene.cellElevations[key] ?? 0;
      if (!pointInStencil(scene.scale, stencil, cx, cy, cellZ, 5)) continue;
      if (
        stencil.wallClipped &&
        !hasLineOfSight(
          scene,
          stencil.originX,
          stencil.originY,
          stencil.originZ + 1,
          cx,
          cy,
          cellZ + 2.5,
        )
      ) {
        continue;
      }
      affectedCells.add(key);
    }
  }

  const hitTokenIds: string[] = [];
  for (const [eid, token] of Object.entries(scene.tokens).sort(([a], [b]) => a.localeCompare(b))) {
    if (!pointInStencil(scene.scale, stencil, token.x, token.y, token.zElevation, token.height)) {
      continue;
    }
    if (
      stencil.wallClipped &&
      !hasLineOfSight(
        scene,
        stencil.originX,
        stencil.originY,
        stencil.originZ + 1,
        token.x,
        token.y,
        token.zElevation + token.height * 0.5,
      )
    ) {
      continue;
    }
    hitTokenIds.push(eid);
  }

  return { affectedCells, hitTokenIds };
}

export function formatScalePillLabel(scale: SpatialScaleConfig): string {
  const unitNoun =
    scale.topology === "square"
      ? "sq"
      : scale.topology === "hex_pointy" || scale.topology === "hex_flat"
        ? "hex"
        : "unit";
  const formattedDistance = Number.isInteger(scale.cellDistance)
    ? String(scale.cellDistance)
    : String(roundPrecision(scale.cellDistance, 2));
  return `1 ${unitNoun} = ${formattedDistance} ${scale.distanceUnit}`;
}

export function resolveTokenPresentation(
  token: TokenSpatialState,
  perspective: VttPerspective,
): {
  displayName: string;
  disguiseBadge: string | null;
} {
  if (perspective === "player" && token.disguiseAlias && !token.disguiseSeenThrough) {
    return {
      displayName: token.disguiseAlias,
      disguiseBadge: "Alias",
    };
  }
  if (perspective === "gm" && token.disguiseAlias) {
    return {
      displayName: token.trueName,
      disguiseBadge: `Disguised: ${token.disguiseAlias}`,
    };
  }
  return {
    displayName: token.trueName,
    disguiseBadge: null,
  };
}

export function filterAnnotationsForPerspective(
  annotations: readonly MapAnnotation[],
  perspective: VttPerspective,
): MapAnnotation[] {
  if (perspective === "gm") {
    return [...annotations];
  }
  return annotations.filter((ann) => !ann.gmOnly);
}
