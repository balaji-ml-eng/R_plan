/** Pipes, drains and manholes under the finished ground, drawn deeper than life so they can be told apart. */
import * as THREE from "three";
import { fmt } from "./draw";
import { label } from "./textures";
import type { Option, Pt } from "./types";

export const DEEPER = 3;
export const PIPES = { sewer: "#d9772b", water: "#2f9be0", drain: "#59636d" };

/** `top(x, y)` is the scene height of the ground; `metre` is the scene height of one real metre below it. */
export function underground(option: Option, top: (x: number, y: number) => number, metre: number, cx: number, cy: number, size: number): THREE.Group {
  const group = new THREE.Group();
  const s = option.services, net = s.underground;
  const at = (x: number, y: number, depth: number) => new THREE.Vector3(x - cx, top(x, y) - depth * metre, cy - y);
  const tube = new THREE.CylinderGeometry(1, 1, 1, 10);
  const up = new THREE.Vector3(0, 1, 0);
  const paint = new Map<string, THREE.MeshStandardMaterial>();
  const material = (colour: string) => {
    let m = paint.get(colour);
    if (!m) paint.set(colour, (m = new THREE.MeshStandardMaterial({ color: colour, roughness: 0.5 })));
    return m;
  };
  const run = (a: THREE.Vector3, b: THREE.Vector3, radius: number, colour: string) => {
    const along = b.clone().sub(a), length = along.length();
    if (length < 0.05) return;
    const mesh = new THREE.Mesh(tube, material(colour));
    mesh.position.copy(a).addScaledVector(along, 0.5);
    mesh.quaternion.setFromUnitVectors(up, along.normalize());
    mesh.scale.set(radius, length, radius);
    group.add(mesh);
  };
  /** A pipe laid at one depth, following the ground. */
  const laid = (lines: Pt[][], depth: number, radius: number, colour: string) => {
    for (const line of lines)
      for (let i = 1; i < line.length; i++) {
        const [ax, ay] = line[i - 1], [bx, by] = line[i];
        const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / 4));
        const p = (k: number) => at(ax + ((bx - ax) * k) / n, ay + ((by - ay) * k) / n, depth);
        for (let k = 0; k < n; k++) run(p(k), p(k + 1), radius, colour);
      }
  };
  laid(s.drains, 0.45, 0.17, PIPES.drain);
  laid(s.water, 1, 0.14, PIPES.water);
  if (!net) return group;

  for (const [ax, ay, da, bx, by, db] of net.pipes) run(at(ax, ay, da), at(bx, by, db), 0.3, PIPES.sewer);
  const text = Math.max(1.3, size / 55);
  const chamber = new THREE.MeshStandardMaterial({ color: "#c9c4b6", roughness: 0.8, transparent: true, opacity: 0.55, depthWrite: false });
  const chamberShape = new THREE.CylinderGeometry(0.65, 0.65, 1, 16);
  net.manholes.forEach((m) => {
    const lid = at(m.x, m.y, 0), bottom = at(m.x, m.y, m.depth + 0.15);
    const shaft = new THREE.Mesh(chamberShape, chamber);
    shaft.position.copy(lid).add(bottom).multiplyScalar(0.5);
    shaft.scale.y = lid.y - bottom.y;
    group.add(shaft);
    run(at(m.x, m.y, -0.02), at(m.x, m.y, 0.08), 0.75, "#2b2f33");
    const tag = label(`${fmt(m.depth, 2)} m`, text, "#ffffff", "#8a4a17");
    tag.position.copy(lid);
    tag.position.y += text * 0.9;
    group.add(tag);
  });
  const end = label(`To ${net.to}, ${fmt(net.outfall.depth, 2)} m deep`, text * 1.25, "#ffffff", "#5b2d0a");
  end.position.copy(at(net.outfall.x, net.outfall.y, 0));
  end.position.y += text * 3;
  group.add(end);
  return group;
}
