import * as Cesium from "cesium";

// Camera framing math for the regional Cesium scene. Pure Cesium math: no
// WebGL, no scene, so it can be unit-tested against the real library.
//
// The runtime used to place the camera directly above the configured centre and
// tilt it. With the camera pitched (-55 degrees) the viewed ground point is
// then far from the centre: the centre sits at the camera's nadir, which a
// pitched view does not show. At the 450 km initial height the viewed point is
// about 315 km north of the centre, so "Recenter PR" framed open ocean, and a
// 3D site flight put the site at the edge of (or below) the frame.
//
// `framedCameraDestination` instead places the camera behind the centre, along
// the heading, so the pitched view ray lands on the centre.

const CORRECTION_ITERATIONS = 40;
const TOLERANCE_M = 0.001;

interface TargetFrame {
  enuToFixed: Cesium.Matrix4;
  fixedToEnu: Cesium.Matrix4;
}

/**
 * Where a camera placed at `offset` (metres east and north of the target, in the
 * target's tangent plane) at `heightM` above the ellipsoid sees the ground at the
 * given heading and pitch, expressed as metres east and north of the target.
 * Undefined when the view ray misses the ellipsoid.
 */
function viewFromOffset(
  target: TargetFrame,
  offset: { east: number; north: number },
  heightM: number,
  headingRad: number,
  pitchRad: number,
): { hit: { east: number; north: number }; position: Cesium.Cartesian3 } | undefined {
  const onTangentPlane = Cesium.Matrix4.multiplyByPoint(
    target.enuToFixed,
    new Cesium.Cartesian3(offset.east, offset.north, 0),
    new Cesium.Cartesian3(),
  );
  const geodetic = Cesium.Ellipsoid.WGS84.cartesianToCartographic(onTangentPlane);
  if (!geodetic) return undefined;
  const position = Cesium.Cartesian3.fromRadians(geodetic.longitude, geodetic.latitude, heightM);

  // Cesium interprets setView heading and pitch in the east-north-up frame at the
  // camera's own position. That frame is rotated against the target's by the
  // convergence of the meridians, which is why a heading other than due north
  // needs a sideways correction as well as a setback.
  const localDirection = new Cesium.Cartesian3(
    Math.sin(headingRad) * Math.cos(pitchRad),
    Math.cos(headingRad) * Math.cos(pitchRad),
    Math.sin(pitchRad),
  );
  const cameraEnu = Cesium.Transforms.eastNorthUpToFixedFrame(position);
  const direction = Cesium.Matrix4.multiplyByPointAsVector(cameraEnu, localDirection, new Cesium.Cartesian3());
  const ray = new Cesium.Ray(position, direction);
  const interval = Cesium.IntersectionTests.rayEllipsoid(ray, Cesium.Ellipsoid.WGS84);
  if (!interval) return undefined;
  const point = Cesium.Ray.getPoint(ray, interval.start, new Cesium.Cartesian3());
  const local = Cesium.Matrix4.multiplyByPoint(target.fixedToEnu, point, new Cesium.Cartesian3());
  return { hit: { east: local.x, north: local.y }, position };
}

/**
 * Camera position, at exactly `heightM` above the ellipsoid, from which a view
 * at `headingRad` and `pitchRad` (Cesium's setView convention) looks at
 * `center` (longitude, latitude in degrees).
 *
 * Starts from the flat estimate (`height / tan(pitch)` behind the centre) and
 * moves the camera by the negative of where the view lands relative to the
 * centre until it lands on it. At 450 km or more the Earth's curvature moves the
 * flat estimate off by kilometres, and away from due north the meridian
 * convergence adds a sideways error, so the estimate alone is not enough. A
 * translation moves the hit point almost one for one, so this converges in a few
 * steps.
 *
 * Falls back to the camera directly above the centre (the previous behaviour)
 * when the view does not reach the ground, for example at a near-horizontal
 * pitch.
 */
export function framedCameraDestination(
  center: readonly [number, number],
  heightM: number,
  headingRad: number,
  pitchRad: number,
): Cesium.Cartesian3 {
  const [longitude, latitude] = center;
  const above = Cesium.Cartesian3.fromDegrees(longitude, latitude, heightM);
  if (!Number.isFinite(heightM) || heightM <= 0 || pitchRad >= -0.01) return above;

  const enuToFixed = Cesium.Transforms.eastNorthUpToFixedFrame(Cesium.Cartesian3.fromDegrees(longitude, latitude, 0));
  const target: TargetFrame = {
    enuToFixed,
    fixedToEnu: Cesium.Matrix4.inverseTransformation(enuToFixed, new Cesium.Matrix4()),
  };

  const flatSetbackM = heightM / Math.tan(-pitchRad);
  let offset = {
    east: -Math.sin(headingRad) * flatSetbackM,
    north: -Math.cos(headingRad) * flatSetbackM,
  };
  let best: Cesium.Cartesian3 | undefined;
  for (let i = 0; i < CORRECTION_ITERATIONS; i++) {
    const view = viewFromOffset(target, offset, heightM, headingRad, pitchRad);
    if (!view) return above;
    best = view.position;
    if (Math.hypot(view.hit.east, view.hit.north) <= TOLERANCE_M) return view.position;
    offset = { east: offset.east - view.hit.east, north: offset.north - view.hit.north };
  }
  return best ?? above;
}

/**
 * Longitude and latitude (degrees) of the ground point at the centre of the
 * canvas. Falls back to the camera's nadir when the centre ray does not reach
 * the ellipsoid (a view toward the horizon or space).
 */
export function viewCenterOnGround(
  camera: Cesium.Camera,
  canvasWidthPx: number,
  canvasHeightPx: number,
): [number, number] {
  const ray = camera.getPickRay(new Cesium.Cartesian2(canvasWidthPx / 2, canvasHeightPx / 2));
  const interval = ray ? Cesium.IntersectionTests.rayEllipsoid(ray, Cesium.Ellipsoid.WGS84) : undefined;
  const point = ray && interval ? Cesium.Ray.getPoint(ray, interval.start, new Cesium.Cartesian3()) : camera.positionWC;
  const geodetic = Cesium.Cartographic.fromCartesian(point);
  return [Cesium.Math.toDegrees(geodetic.longitude), Cesium.Math.toDegrees(geodetic.latitude)];
}
