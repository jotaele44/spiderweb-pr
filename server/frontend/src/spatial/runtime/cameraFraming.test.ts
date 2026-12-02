// @vitest-environment node
// Pure Cesium math (no WebGL), so this runs against the real library.
import * as Cesium from "cesium";
import { describe, expect, it } from "vitest";

import { framedCameraDestination } from "./cameraFraming";

const toRadians = Cesium.Math.toRadians;

/** Where a camera at `position` looking along heading/pitch sees the ground. */
function viewedGround(position: Cesium.Cartesian3, headingRad: number, pitchRad: number): Cesium.Cartesian3 | undefined {
  const local = new Cesium.Cartesian3(
    Math.sin(headingRad) * Math.cos(pitchRad),
    Math.cos(headingRad) * Math.cos(pitchRad),
    Math.sin(pitchRad),
  );
  const enu = Cesium.Transforms.eastNorthUpToFixedFrame(position);
  const direction = Cesium.Matrix4.multiplyByPointAsVector(enu, local, new Cesium.Cartesian3());
  const ray = new Cesium.Ray(position, direction);
  const interval = Cesium.IntersectionTests.rayEllipsoid(ray, Cesium.Ellipsoid.WGS84);
  return interval ? Cesium.Ray.getPoint(ray, interval.start, new Cesium.Cartesian3()) : undefined;
}

const CASES: readonly { name: string; center: [number, number]; heightM: number }[] = [
  { name: "initial regional view (450 km)", center: [-66.35, 18.22], heightM: 450_000 },
  { name: "the height cap (1,050 km)", center: [-66.35, 18.22], heightM: 1_050_000 },
  { name: "a 3D site flight (zoom 11, about 19.5 km)", center: [-66.15, 18.4], heightM: 19_531 },
  { name: "the minimum height (250 m)", center: [-66.07, 18.45], heightM: 250 },
  { name: "a high-latitude centre", center: [10, 60], heightM: 450_000 },
];

describe("framedCameraDestination", () => {
  for (const { name, center, heightM } of CASES) {
    for (const headingDeg of [0, 45, 270]) {
      it(`aims the pitched view at the centre: ${name}, heading ${headingDeg}`, () => {
        const heading = toRadians(headingDeg);
        const pitch = toRadians(-55);
        const destination = framedCameraDestination(center, heightM, heading, pitch);

        // The camera is exactly at the requested height.
        const camera = Cesium.Cartographic.fromCartesian(destination);
        expect(Math.abs(camera.height - heightM)).toBeLessThan(0.001);

        // The pitched view lands on the centre, within a metre.
        const hit = viewedGround(destination, heading, pitch);
        expect(hit).toBeDefined();
        const target = Cesium.Cartesian3.fromDegrees(center[0], center[1], 0);
        expect(Cesium.Cartesian3.distance(hit!, target)).toBeLessThan(1);
      });
    }
  }

  it("puts the camera behind the centre, away from the heading", () => {
    const center: [number, number] = [-66.35, 18.22];
    const destination = framedCameraDestination(center, 450_000, 0, toRadians(-55));
    const camera = Cesium.Cartographic.fromCartesian(destination);
    // Heading 0 looks north, so the camera sits south of the centre.
    expect(Cesium.Math.toDegrees(camera.latitude)).toBeLessThan(center[1] - 2);
    expect(Cesium.Math.toDegrees(camera.longitude)).toBeCloseTo(center[0], 3);
  });

  it("differs from the flat height/tan(pitch) estimate by kilometres at 450 km (why it is solved)", () => {
    const center: [number, number] = [-66.35, 18.22];
    const flatSetbackM = 450_000 / Math.tan(toRadians(55));
    const destination = framedCameraDestination(center, 450_000, 0, toRadians(-55));
    const camera = Cesium.Cartographic.fromCartesian(destination);
    const centrePoint = Cesium.Cartesian3.fromDegrees(center[0], center[1], 0);
    const cameraGround = Cesium.Cartesian3.fromRadians(camera.longitude, camera.latitude, 0);
    const solvedSetbackM = Cesium.Cartesian3.distance(cameraGround, centrePoint);
    expect(Math.abs(solvedSetbackM - flatSetbackM)).toBeGreaterThan(1000);
    // Still the same order of magnitude as the flat estimate.
    expect(solvedSetbackM / flatSetbackM).toBeGreaterThan(0.8);
    expect(solvedSetbackM / flatSetbackM).toBeLessThan(1.2);
  });

  it("is stable for a straight-down pitch: the camera stays (almost) above the centre", () => {
    // Cesium derives the "up" of a camera's local frame from its Cartesian
    // position, which at 450 km is about 60 m off the true vertical, so even a
    // straight-down camera is placed a few tens of metres from the point below.
    const center: [number, number] = [-66.35, 18.22];
    const destination = framedCameraDestination(center, 450_000, 0, toRadians(-90));
    const camera = Cesium.Cartographic.fromCartesian(destination);
    expect(Math.abs(camera.height - 450_000)).toBeLessThan(0.001);
    const below = Cesium.Cartesian3.fromRadians(camera.longitude, camera.latitude, 0);
    const target = Cesium.Cartesian3.fromDegrees(center[0], center[1], 0);
    expect(Cesium.Cartesian3.distance(below, target)).toBeLessThan(100);
    const hit = viewedGround(destination, 0, toRadians(-90));
    expect(Cesium.Cartesian3.distance(hit!, target)).toBeLessThan(1);
  });

  it("falls back to the camera above the centre for a near-horizontal or invalid request", () => {
    const center: [number, number] = [-66.35, 18.22];
    const above = Cesium.Cartesian3.fromDegrees(center[0], center[1], 450_000);
    expect(Cesium.Cartesian3.equalsEpsilon(framedCameraDestination(center, 450_000, 0, toRadians(-0.2)), above, 0, 1e-6)).toBe(true);
    expect(Cesium.Cartesian3.equalsEpsilon(framedCameraDestination(center, 450_000, 0, toRadians(10)), above, 0, 1e-6)).toBe(true);
    const nan = framedCameraDestination(center, Number.NaN, 0, toRadians(-55));
    expect(Number.isNaN(nan.x)).toBe(true); // same as the previous behaviour for a non-finite height
  });
});
